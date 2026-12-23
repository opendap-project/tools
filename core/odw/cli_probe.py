"""odw cli probes: run an executable's safe probes (--help, an unknown flag, a read-only --json call).

Every probe runs with stdin at end of file and no terminal, a timeout, an empty temporary working folder, and,
on macOS, inside a sandbox that denies the network and every file write outside that folder, the uv cache and
Python virtual environments: a probe never changes state even when the executable ignores its arguments.
Spec: docs/specs/cli-conformance.md.
"""
import concurrent.futures
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile

UNKNOWN_FLAG = "--odw-no-such-flag"
# The umbrella's own read-only --json call (command standard §4). Every other tool declares its call in its
# tools.toml (`probe`); an executable that declares --json without one is unverified.
UMBRELLA_PROBE = ["help", "--json"]


def json_args(entry, ws):
    """The read-only --json calls of an entry, each a list of arguments with {root} and {workspace} resolved; None
    when it has none."""
    if entry.get("kind") == "umbrella":
        return [list(UMBRELLA_PROBE)]
    calls = entry.get("json_probe")
    if not calls:
        return None
    root = str(pathlib.Path(ws) / entry["declared_in"])
    return [[a.replace("{root}", root).replace("{workspace}", str(ws)) for a in call] for call in calls]


def _uv_cache():
    env = os.environ.get("UV_CACHE_DIR")
    return pathlib.Path(env) if env else pathlib.Path.home() / ".cache" / "uv"


def sandbox_profile(tmp):
    """A macOS sandbox profile: everything allowed except the network and writes outside the listed places."""
    allowed = [pathlib.Path(tmp).resolve(), _uv_cache().resolve()]
    writable = " ".join(f'(subpath "{p}")' for p in allowed)
    return ("(version 1)(allow default)(deny network*)(deny file-write*)"
            f'(allow file-write* {writable} (subpath "/dev") (regex #"/\\.venv/"))')


def command(path, mode):
    """How to start a file: directly when executable, else through its interpreter."""
    p = str(path)
    if mode == "100755":
        return [p]
    return ["python3", p] if p.endswith(".py") else ["sh", p]


def run(argv, timeout=20.0, workspace=None):
    """One probe: {argv, exit, stdout, stderr, timed_out, sandboxed}."""
    with tempfile.TemporaryDirectory(prefix="odw-cli-probe-") as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(TMPDIR=tmp, NO_COLOR="1")
        if workspace:
            env["ODAP_WORKSPACE_DIR"] = str(workspace)
        sandboxed = bool(shutil.which("sandbox-exec"))
        full = ["sandbox-exec", "-p", sandbox_profile(tmp), *argv] if sandboxed else list(argv)
        try:
            proc = subprocess.Popen(full, cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, start_new_session=True)
        except OSError as e:
            return {"argv": list(argv), "exit": None, "stdout": "", "stderr": str(e), "timed_out": False,
                    "sandboxed": sandboxed}
        try:
            so, se = proc.communicate(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            # The whole process group goes, so a child holding the pipes cannot keep the probe waiting.
            os.killpg(proc.pid, signal.SIGKILL)
            so, se = proc.communicate()
            timed_out = True
        out = {"exit": None if timed_out else proc.returncode, "stdout": so.decode(errors="replace"),
               "stderr": se.decode(errors="replace"), "timed_out": timed_out}
    out.update(argv=list(argv), sandboxed=sandboxed)
    return out


def probe(entry, ws, timeout=20.0):
    """The probes of one inventory entry, or None when it may not be run."""
    if not entry["probe"]:
        return None
    limited = entry.get("probe_scope") == "sandboxed-help"
    if limited and not shutil.which("sandbox-exec"):
        return None
    # A built Cargo umbrella runs as its binary; its entry path is the source it was built from.
    base = [entry["exec"]] if entry.get("exec") else command(pathlib.Path(ws) / entry["path"], entry["mode"])
    res = {"help": run(base + ["--help"], timeout, ws), "unknown_flag": run(base + [UNKNOWN_FLAG], timeout, ws)}
    calls = [] if limited else json_args(entry, ws)
    if not calls:
        return res
    res["json_calls"] = [run(base + args, timeout, ws) for args in calls]
    res["json"] = res["json_calls"][0]
    return res


def probe_all(entries, ws, timeout=20.0, jobs=4):
    """{path: probes} for every entry, `jobs` at a time."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = {e["path"]: pool.submit(probe, e, ws, timeout) for e in entries}
        return {path: f.result() for path, f in futures.items()}
