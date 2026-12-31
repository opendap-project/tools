"""Check the built Blackbird OS images against Debian's security, updates and backports archives.

Reads every built image's package manifest (blackbird os/image/mkosi.output/*.manifest, found
through ODAP_BLACKBIRD_DIR or the workspace's blackbird row), downloads the current
package indexes and lists every package with a newer version available. Records the run in
<workspace>/.state/security-check so the weekly reminder knows when it last ran. --due only reads that
record (or the one --record names) and says whether the next check is due: no checkout, no download, no write.

Exit code: 0 = up to date (--due: not due), 1 = updates available (--due: due), 2 = error.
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


INTERVAL_DAYS = 7


def last_run(record):
    """The time of the last run in a record (its first line, Unix seconds), or None when there is no record or it
    does not start with one. Never read through a link, nor a file another user owns."""
    try:
        st = os.lstat(record)
    except FileNotFoundError:
        return None
    if os.path.islink(record) or not os.path.isfile(record) or st.st_uid != os.getuid():
        raise clikit.CliError("record.unsafe", f"{record} is not a file this user owns",
                              "the run record is read only from the user's own file, never through a link",
                              f"ls -l {record}", status=2)
    with open(record, encoding="utf-8", errors="replace") as f:
        first = f.readline().strip()
    return int(first) if first.isdigit() else None


def due_result(record, interval_days, now):
    """opendap.check-result/v1 with one result `due`: fail when the last run is interval_days or more ago, or
    unknown; value is its age in whole days (None when it never ran)."""
    last = last_run(record)
    age = None if last is None else int((now - last) // 86400)
    due = age is None or age >= interval_days
    when = "never" if age is None else f"{age} days ago"
    verb = "Due" if due else "Not due"
    result = {"id": "due", "rule": f"every {interval_days} days", "verdict": "fail" if due else "pass",
              "message": f"{verb}: the last security check ran {when} (every {interval_days} days)", "value": age}
    return {"schema": "opendap.check-result/v1", "tool": {"name": TOOL}, "subject": {"path": str(record)},
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": [result]}


def default_record():
    ws = workspace.root(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(state_dir(ws), "security-check")


def state_dir(ws):
    return os.path.join(str(ws) if ws else os.path.expanduser("~/.local/state/opendap"), ".state")


def run_due(args):
    if args.dry_run:
        raise clikit.CliError("input.invalid", "--due records nothing: --dry-run does not apply",
                              "--due only reads the record", f"{TOOL} --due", status=2)
    if args.interval_days < 1:
        raise clikit.CliError("input.invalid", f"--interval-days {args.interval_days}: at least 1",
                              "the interval is a whole number of days", f"{TOOL} --due --interval-days 7", status=2)
    doc = due_result(args.record or default_record(), args.interval_days, time.time())
    (r,) = doc["results"]
    print(json.dumps(doc) if args.json else r["message"])
    return 1 if r["verdict"] == "fail" else 0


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
    """The union of every built output's Debian packages (disk, oci, sysroot, …)."""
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
                       examples=["odw security-check", "odw security-check --json --dry-run",
                                 "odw security-check --due --json"])
    ap.add_argument("--json", action="store_true", help="opendap.check-result/v1: one fail per newer package")
    ap.add_argument("--dry-run", action="store_true", help="do not record the run in .state/security-check")
    ap.add_argument("--due", action="store_true",
                    help="only say whether the next check is due, from the run record (exit 1 when due)")
    ap.add_argument("--record", metavar="FILE", help="with --due: the run record to read (default: the one a run writes)")
    ap.add_argument("--interval-days", type=int, metavar="N",
                    help=f"with --due: days between checks (default {INTERVAL_DAYS})")
    args = ap.parse_args(argv)
    if not args.due and (args.record is not None or args.interval_days is not None):
        raise clikit.CliError("input.invalid", "--record and --interval-days go with --due",
                              "they only choose what --due reads", f"{TOOL} --due --record FILE", status=2)
    if args.due:
        if args.interval_days is None:
            args.interval_days = INTERVAL_DAYS
        return run_due(args)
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
    state = state_dir(workspace.root(os.path.dirname(os.path.abspath(__file__))))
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
