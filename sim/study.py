"""odw sim's studies: discover checks.toml files, load and validate them, and fetch the models they declare (vendor
files from the parts cache, open models from the libs release the study's component pins).

The checks.toml format is in cli.py's docstring (odw sim --help). Standard library only (Python 3.11 or later).
"""
import glob
import hashlib
import os
import re
import subprocess
import sys
import tomllib
import zipfile

HERE = os.path.dirname(os.path.realpath(__file__))
PARTS_SYNC = os.path.join(HERE, "..", "parts", "sync.py")  # the parts domain's file sync (HL-126)
sys.path.append(os.path.join(HERE, "..", "core"))  # core/: odw.fetch, the one fetch cache (HL-12); last: never shadows
from odw import fetch, workspace  # noqa: E402
REDUCE = ("first", "last", "min", "max", "all")
CHECK_KEYS = {"id", "description", "netlist", "command", "params", "measure", "pattern", "reduce",
              "min", "max", "unit", "source", "models", "timeout"}
MODEL_KEYS = {"id", "source", "manufacturer", "mpn", "file", "member", "dest", "sha256"}   # a vendor model
LIBS_MODEL_KEYS = {"id", "source", "path", "dest", "sha256"}   # a model from the libs release the component pins


class ConfigError(Exception):
    pass


# ---------------------------------------------------------------- loading


def inside(rel):
    """True for a relative path with no '..' part: one that stays in the folder it is read against."""
    return bool(rel) and not os.path.isabs(rel) and ".." not in rel.replace("\\", "/").split("/")


def discover(path):
    """(report folder, checks.toml files): one study, a repository's studies/<domain>/<study>/ and sim/<study>/
    (the old layout, kept until its last study moves), or a folder of studies one or two levels deep."""
    path = os.path.abspath(path)
    if os.path.isfile(os.path.join(path, "checks.toml")):
        return os.path.dirname(path), [os.path.join(path, "checks.toml")]
    sim, studies = os.path.join(path, "sim"), os.path.join(path, "studies")
    if os.path.isdir(sim) or os.path.isdir(studies):
        old = sorted(glob.glob(os.path.join(sim, "*", "checks.toml")))
        new = sorted(glob.glob(os.path.join(studies, "*", "*", "checks.toml")))
        # the report goes to sim/ only while it still holds checks: leftovers there never take it from studies/
        return (sim if old or not os.path.isdir(studies) else studies), old + new
    return path, sorted(glob.glob(os.path.join(path, "*", "checks.toml"))
                        + glob.glob(os.path.join(path, "*", "*", "checks.toml")))


def load_study(path):
    study = os.path.basename(os.path.dirname(path))
    where = os.path.relpath(path)
    try:
        data = tomllib.load(open(path, "rb"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{where}: {e}")
    if data.get("version") != 1:
        raise ConfigError(f"{where}: 'version = 1' is required")
    extra = set(data) - {"version", "model", "check"}
    if extra:
        raise ConfigError(f"{where}: unknown keys {sorted(extra)}")
    models = {}
    for m in data.get("model", []):
        source = m.get("source", "parts")
        if source not in ("parts", "libs"):
            raise ConfigError(f"{where}: model {m.get('id')}: source must be \"parts\" (default) or \"libs\"")
        keys, required = ((LIBS_MODEL_KEYS, ("id", "path", "dest", "sha256")) if source == "libs" else
                          (MODEL_KEYS, ("id", "manufacturer", "mpn", "file", "dest", "sha256")))
        if set(m) - keys:
            raise ConfigError(f"{where}: model {m.get('id')}: unknown keys {sorted(set(m) - keys)}")
        for k in required:
            if not isinstance(m.get(k), str) or not m[k]:
                raise ConfigError(f"{where}: model {m.get('id', '?')}: '{k}' is required")
        if not inside(m["dest"]):
            raise ConfigError(f"{where}: model {m['id']}: dest must be inside the study")
        if source == "libs" and not inside(m["path"]):
            raise ConfigError(f"{where}: model {m['id']}: path must be inside the libs release (relative, no '..')")
        if m["id"] in models:
            raise ConfigError(f"{where}: model id {m['id']} is used twice")
        models[m["id"]] = m
    checks, ids = [], set()
    for c in data.get("check", []):
        cid = c.get("id")
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", cid):
            raise ConfigError(f"{where}: every check needs an id ([A-Za-z0-9._-]+)")
        if cid in ids:
            raise ConfigError(f"{where}: check id {cid} is used twice")
        ids.add(cid)
        bad = lambda msg: ConfigError(f"{where}: check {cid}: {msg}")
        if set(c) - CHECK_KEYS:
            raise bad(f"unknown keys {sorted(set(c) - CHECK_KEYS)}")
        if ("netlist" in c) == ("command" in c):
            raise bad("needs exactly one of netlist, command")
        if "command" in c and not (isinstance(c["command"], list) and c["command"]
                                   and all(isinstance(a, str) for a in c["command"])):
            raise bad("command must be a list of strings")
        if "params" in c and "netlist" not in c:
            raise bad("params apply to a netlist only")
        if ("measure" in c) == ("pattern" in c):
            raise bad("needs exactly one of measure, pattern")
        if "pattern" in c:
            try:
                if re.compile(c["pattern"], re.M).groups < 1:
                    raise bad("pattern needs a capturing group for the value")
            except re.error as e:
                raise bad(f"pattern: {e}")
        if c.get("reduce", "first") not in REDUCE:
            raise bad(f"reduce must be one of {', '.join(REDUCE)}")
        if "min" not in c and "max" not in c:
            raise bad("needs a min or a max limit")
        for k in ("min", "max"):
            if k in c and not isinstance(c[k], (int, float)):
                raise bad(f"{k} must be a number")
        if not isinstance(c.get("source"), str) or not c["source"].strip():
            raise bad("needs the source of its limit (constraint, ADR or requirement ID)")
        for mid in c.get("models", []):
            if mid not in models:
                raise bad(f"model {mid} is not declared in a [[model]] table")
        c = dict(c, study=study, dir=os.path.dirname(path))
        checks.append(c)
    return models, checks


# ---------------------------------------------------------------- models


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def parts_cache(m):
    """The model's file in the parts cache: the maker folder is the manufacturer key derived from its display name
    (HL-60), and a display-name folder from an older cache is adopted on first use."""
    return str(fetch.part_path(fetch.maker_key(m["manufacturer"]), m["mpn"], m["file"], legacy=m["manufacturer"]))


def git_ignored(study_dir, rel):
    r = subprocess.run(["git", "-C", study_dir, "check-ignore", "-q", "--no-index", rel],
                       capture_output=True)
    return r.returncode == 0


def model_state(study_dir, m):
    """'ok', or why the model is not usable."""
    dest = os.path.join(study_dir, m["dest"])
    if not os.path.isfile(dest):
        return f"missing {m['dest']} (odw sim fetch)"
    if sha256(dest) != m["sha256"]:
        return f"{m['dest']} does not match its sha256"
    return "ok"


def component_toml(study_dir):
    """The component.toml of the component that holds the study: the nearest one at or above its folder."""
    d = os.path.abspath(study_dir)
    while True:
        p = os.path.join(d, "component.toml")
        if os.path.isfile(p):
            return p
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def libs_pin(study_dir):
    """The libs tag the study's component pins under [consumes], or None."""
    p = component_toml(study_dir)
    return workspace.consumed(p).get("libs") if p else None


def describe_model(study_dir, m):
    """Where a model comes from, for odw sim list and fetch --dry-run: its source and, from libs, the pinned tag."""
    d = {"study": os.path.basename(study_dir), "id": m["id"], "source": m.get("source", "parts")}
    if d["source"] == "libs":
        d.update(tag=libs_pin(study_dir), path=m["path"])
    else:
        d.update(manufacturer=m["manufacturer"], mpn=m["mpn"], file=m["file"])
    d["dest"] = m["dest"]
    return d


def libs_source(study_dir, m):
    """(file, None): the model's file in the libs release the component pins; (None, why) when it cannot be read."""
    tag = libs_pin(study_dir)
    if not tag:
        where = component_toml(study_dir)
        return None, (f"{os.path.relpath(where) if where else 'the study'}: the component pins no libs release; "
                      f"add libs = \"<tag>\" under [consumes] in its component.toml")
    try:
        root = workspace.pinned_checkout("libs", tag, start=study_dir)
    except Exception as e:  # odw.clikit.CliError: the message and the command that fixes it
        return None, f"{getattr(e, 'message', e)} ({getattr(e, 'fix', '')})".replace(" ()", "")
    root = os.path.realpath(root)
    src = os.path.join(root, m["path"])
    if os.path.commonpath([os.path.realpath(src), root]) != root:
        return None, f"{m['path']} resolves outside libs {tag}; refusing to read it"
    if not os.path.isfile(src):
        return None, f"{m['path']} is not in libs {tag} ({root})"
    return src, None


def fetch_model(study_dir, m, log):
    if not git_ignored(study_dir, m["dest"]):
        return f"{m['dest']} is not ignored by git: models are never committed"
    if m.get("source") == "libs":
        src, why = libs_source(study_dir, m)   # checked even when dest is current: the pin may have moved
        if why:
            return why
    if model_state(study_dir, m) == "ok":
        return "ok"
    if m.get("source") != "libs":
        try:
            src = parts_cache(m)
        except ValueError as e:
            return f"{m['id']}: {e}"
        if not os.path.isfile(src):
            r = subprocess.run([sys.executable, PARTS_SYNC, "--mpn", m["mpn"]], capture_output=True, text=True)
            log(r.stdout.rstrip())
            if not os.path.isfile(src):
                return f"{m['file']} is not in the parts cache: add it to libs parts/manifest.toml (mpn {m['mpn']}) or place it at {src}"
    dest = os.path.join(study_dir, m["dest"])
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    root = os.path.realpath(study_dir)
    if os.path.islink(dest) or os.path.commonpath([os.path.realpath(dest), root]) != root:
        return f"{m['dest']} is a link or resolves outside the study; refusing to write it"
    if m.get("member"):
        try:
            with zipfile.ZipFile(src) as z, z.open(m["member"]) as f:
                data = f.read()
        except (zipfile.BadZipFile, KeyError) as e:
            return f"{m['file']}: cannot extract {m['member']}: {e}"
    else:
        with open(src, "rb") as f:
            data = f.read()
    if hashlib.sha256(data).hexdigest() != m["sha256"]:
        if m.get("source") == "libs":
            return f"{m['path']} in libs {libs_pin(study_dir)} does not match its sha256 (a new model in this release?)"
        return f"{m['file']}: {m.get('member', m['file'])} does not match its sha256 (a new model revision?)"
    with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644), "wb") as f:
        f.write(data)
    return "ok"
