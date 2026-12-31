"""Check the built Blackbird OS images against Debian's security, updates and backports archives.

Reads every built image's package manifest (blackbird os/image/mkosi.output/*.manifest, found
through ODAP_BLACKBIRD_DIR or the workspace's blackbird row), downloads the current
package indexes and lists every package with a newer version available. Records the run in
<workspace>/.state/security-check so the weekly reminder knows when it last ran.

Exit code: 0 = up to date, 1 = updates available, 2 = error.
"""
import configparser
import datetime
import glob
import json
import lzma
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

from odw import clikit, workspace

TOOL = "odw security-check"
ARCH = "arm64"
SECURITY = "https://security.debian.org/debian-security"
SUITES = [("security", "trixie-security"), ("updates", "trixie-updates"), ("backports", "trixie-backports")]


def mirror(os_folder):
    """The image's Debian mirror: Mirror= in blackbird's os/image/mkosi.conf, the one place it is stated."""
    conf = configparser.ConfigParser(strict=False, interpolation=None)
    conf.optionxform = str
    conf.read(os.path.join(os_folder, "image", "mkosi.conf"))
    try:
        return conf["Distribution"]["Mirror"].rstrip("/")
    except KeyError:
        raise clikit.CliError("mirror.not_found", "no Mirror= in os/image/mkosi.conf's [Distribution]",
                              "the image's apt mirror is stated in its mkosi.conf",
                              "set Mirror= in blackbird os/image/mkosi.conf", status=2) from None


def indexes(mirror_url):
    """(label, base URL, suite) of every archive the check reads: Debian's security archive, the rest the mirror."""
    return [(label, SECURITY if label == "security" else mirror_url, suite) for label, suite in SUITES]


def _order(c):
    """dpkg's order of one character of a non-digit part: ~ first, then the end, letters, then the rest."""
    if not c:
        return 0
    if c == "~":
        return -1
    if c.isdigit():
        return 0
    return ord(c) if c.isalpha() else ord(c) + 256


def _cmp_part(a, b):
    while a or b:
        na, nb = re.match(r"^[^0-9]*", a).group(), re.match(r"^[^0-9]*", b).group()
        a, b = a[len(na):], b[len(nb):]
        for i in range(max(len(na), len(nb))):
            ca = _order(na[i]) if i < len(na) else 0
            cb = _order(nb[i]) if i < len(nb) else 0
            if ca != cb:
                return (ca > cb) - (ca < cb)
        da, db = re.match(r"^[0-9]*", a).group(), re.match(r"^[0-9]*", b).group()
        a, b = a[len(da):], b[len(db):]
        if int(da or 0) != int(db or 0):
            return (int(da or 0) > int(db or 0)) - (int(da or 0) < int(db or 0))
    return 0


def vercmp(a, b):
    """Debian version comparison (epoch:upstream-revision), as dpkg does it: -1, 0 or 1."""
    def split(v):
        e, _, rest = v.partition(":") if ":" in v else ("0", "", v)
        u, _, r = rest.rpartition("-") if "-" in rest else (rest, "", "0")
        return int(e or 0), u, r
    (ea, ua, ra), (eb, ub, rb) = split(a), split(b)
    if ea != eb:
        return (ea > eb) - (ea < eb)
    return _cmp_part(ua, ub) or _cmp_part(ra, rb)


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def parse_index(data):
    """{package: newest version} from an xz-compressed Packages index."""
    pkgs = {}
    for stanza in lzma.decompress(data).decode().split("\n\n"):
        f = dict(re.findall(r"^(Package|Version): (.+)$", stanza, re.M))
        if "Package" in f and (f["Package"] not in pkgs or vercmp(f["Version"], pkgs[f["Package"]]) > 0):
            pkgs[f["Package"]] = f["Version"]
    return pkgs


def index(base, suite):
    path = f"main/binary-{ARCH}/Packages.xz"
    try:
        data = fetch(f"{base}/dists/{suite}/{path}")
    except urllib.error.HTTPError:
        # Some mirrors serve indexes only by hash, as apt fetches them (Acquire-By-Hash).
        release = fetch(f"{base}/dists/{suite}/Release").decode()
        sha = re.search(r"^ ([0-9a-f]{64}) +\d+ " + re.escape(path) + "$", release, re.M).group(1)
        data = fetch(f"{base}/dists/{suite}/main/binary-{ARCH}/by-hash/SHA256/{sha}")
    return parse_index(data)


def os_dir():
    """Blackbird's os/ folder: under ODAP_BLACKBIRD_DIR, else under the blackbird row of a workspace this user
    owns, inside it (odw.workspace)."""
    base = workspace.repo_dir("blackbird", os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(base, "os") if base else None
    return folder if folder and os.path.isdir(folder) else None


def record_run(state, text):
    """Writes state/security-check without following a link: the folder must be this user's real directory,
    and the file is replaced through a temporary file in it."""
    os.makedirs(state, exist_ok=True)
    st = os.lstat(state)
    if not os.path.isdir(state) or os.path.islink(state) or st.st_uid != os.getuid():
        raise clikit.CliError("state.unsafe", f"{state} is not a folder this user owns",
                              "the run record is written only into the user's own .state folder",
                              f"ls -ld {state}", status=2)
    fd, tmp = tempfile.mkstemp(dir=state, prefix=".security-check.")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, os.path.join(state, "security-check"))


def check_result(newer):
    results = [{"id": f"{label}/{name}", "rule": f"trixie-{label}", "verdict": "fail",
                "message": f"{name}: {have} -> {new}", "value": new} for label, name, have, new in sorted(newer)]
    results = results or [{"id": "images", "verdict": "pass",
                           "message": "up to date with trixie-security, trixie-updates and the pinned backports"}]
    return {"schema": "opendap.check-result/v1", "tool": {"name": TOOL},
            "subject": {"repo": "blackbird", "path": "os/image/mkosi.output"},
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": results}


def installed_packages(manifests):
    """The union of every built output's Debian packages (qemu, oci, t1, …)."""
    installed = {}
    for m in manifests:
        with open(m) as f:
            for p in json.load(f).get("packages", []):
                if p.get("type") == "deb":
                    installed[p["name"]] = p["version"]
    return installed


def newer_versions(installed, archives):
    # Backports count only for what the image takes from them: the kernel and packages built for backports.
    pinned = {n for n, v in installed.items() if n.startswith("linux-") or "+bpo" in v or "~bpo" in v}
    newer = []
    for label, base, suite in archives:
        try:
            avail = index(base, suite)
        except (OSError, AttributeError, lzma.LZMAError) as e:
            raise clikit.CliError("download.failed", f"{suite} index from {base}: {e}",
                                  "the Debian archive or the network did not answer",
                                  f"curl -I {base}/dists/{suite}/Release", status=2) from e
        for name, have in installed.items():
            if label == "backports" and name not in pinned:
                continue
            if name in avail and vercmp(avail[name], have) > 0:
                newer.append((label, name, have, avail[name]))
    return newer


def run(argv):
    ap = clikit.Parser(prog=TOOL, summary=clikit.summary("security-check", _tools_toml()),
                       description=__doc__.split("\n\n")[1],
                       examples=["odw security-check", "odw security-check --json --dry-run"])
    ap.add_argument("--json", action="store_true", help="opendap.check-result/v1: one fail per newer package")
    ap.add_argument("--dry-run", action="store_true", help="do not record the run in .state/security-check")
    args = ap.parse_args(argv)
    repo = os_dir()
    if not repo:
        raise clikit.CliError("repo.not_found", "no blackbird checkout with os/", "the images are built from blackbird's os/",
                              "export ODAP_BLACKBIRD_DIR=<blackbird checkout>", status=2)
    manifests = sorted(glob.glob(os.path.join(repo, "image", "mkosi.output", "*.manifest")), key=os.path.getmtime)
    if not manifests:
        raise clikit.CliError("manifest.not_found", "no image manifest in blackbird os/image/mkosi.output",
                              "build an image first", "odw image build", status=2)
    installed = installed_packages(manifests)
    newer = newer_versions(installed, indexes(mirror(repo)))
    ws = workspace.root(os.path.dirname(os.path.abspath(__file__)))
    state = os.path.join(str(ws) if ws else os.path.expanduser("~/.local/state/opendap"), ".state")
    if args.dry_run:
        print(f"{TOOL}: would record the run in {os.path.join(state, 'security-check')}", file=sys.stderr)
    else:
        record_run(state, f"{int(time.time())}\n{len(newer)} updates\n{' '.join(os.path.basename(m) for m in manifests)}\n")
    if args.json:
        print(json.dumps(check_result(newer)))
        return 1 if newer else 0
    print(f"Image manifests: {', '.join(os.path.basename(m) for m in manifests)} ({len(installed)} packages)")
    if not newer:
        print("Up to date with trixie-security, trixie-updates and the pinned backports.")
        return 0
    print(f"{len(newer)} package(s) with newer versions:")
    for label, name, have, new in sorted(newer):
        print(f"  [{label}] {name}: {have} -> {new}")
    return 1


def _tools_toml():
    """image/tools.toml beside this package's folder (the checkout's image domain)."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools.toml")


def main(argv=None):
    return clikit.main(TOOL, run, argv)


if __name__ == "__main__":
    sys.exit(main())
