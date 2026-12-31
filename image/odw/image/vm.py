"""The image build VM (Lima): status, start, stop, shell, and the watcher that stops it when idle.

It holds all its CPUs and memory while it runs, so it stops itself after ODAP_BUILD_VM_IDLE minutes (default 10,
0: never) with no build marker and no `limactl shell` into it. Every use touches a stamp. The watcher does not
poll at a fixed rate: it sleeps until the stamp would expire, then looks again. A use moves the stamp, a build or
a shell ends by touching it, so the watcher wakes at most once per idle period while the VM is in use.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import time

from odw import clikit, workspace

from . import profiles

ROOT = pathlib.Path(__file__).resolve().parents[3]  # the tools root: env/build-vm.yaml
SPEC = ROOT / "env" / "build-vm.yaml"


def name():
    return os.environ.get("ODAP_BUILD_VM") or "blackbird-os-build"


def idle_minutes():
    v = os.environ.get("ODAP_BUILD_VM_IDLE", "10")
    try:
        return max(int(v), 0)
    except ValueError:
        raise clikit.CliError("input.invalid", f"ODAP_BUILD_VM_IDLE={v!r} is not a number of minutes",
                              "0 never stops the VM", "export ODAP_BUILD_VM_IDLE=10", status=2) from None


def need_lima():
    if not shutil.which("limactl"):
        raise clikit.CliError("tool.missing", "limactl not found", "Lima comes with env/Brewfile",
                              'brew bundle --file "${ODAP_TOOLS_DIR:-<tools>}/env/Brewfile"')


def _lima(*args, check=True, capture=False):
    r = subprocess.run(["limactl", *args], text=True, capture_output=capture)
    if check and r.returncode:
        raise clikit.CliError("vm.failed", f"limactl {args[0]} {name()} failed (exit {r.returncode})",
                              "its output above says why", f"limactl list {name()}")
    return r


def status():
    """Running, Stopped, Broken… as Lima reports it; absent when there is no such VM."""
    need_lima()
    r = _lima("list", "--format", "{{.Status}}", name(), check=False, capture=True)
    return (r.stdout.strip() if r.returncode == 0 else "") or "absent"


def _mounts():
    r = _lima("list", "--format", '{{range .Config.Mounts}}{{.Location}}{{"\\n"}}{{end}}', name(),
              check=False, capture=True)
    return set(r.stdout.split())


def stamp():
    return profiles.cache_dir() / f"{name()}.used"


def used():
    stamp().parent.mkdir(parents=True, exist_ok=True)
    stamp().touch()


def up():
    """Start the VM, creating it on first use with this workspace and the host data folder mounted."""
    ws = workspace.root()
    if not ws:
        raise clikit.CliError("workspace.not_found", "no workspace (manifest.toml) above this checkout",
                              "the build VM mounts the workspace", "cd <workspace> && odw image vm start", status=2)
    data = profiles.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    st = status()
    if st == "absent":
        cfg = profiles.cache_dir() / "build-vm.yaml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(SPEC.read_text().replace("__WORKSPACE__", str(ws)).replace("__DATA__", str(data)))
        _lima("start", f"--name={name()}", "--tty=false", str(cfg))
        return
    # A VM made before the data mount existed gets it added (the VM restarts once).
    if str(data) not in _mounts():
        if st == "Running":
            _lima("stop", name())
        _lima("edit", "--tty=false", "--set", f'.mounts += [{{"location": "{data}", "writable": false}}]', name())
        st = status()
    if st != "Running":
        _lima("start", "--tty=false", name())


def stop():
    need_lima()
    _lima("stop", name())


def watch():
    """Start the idle watcher in the background (one per VM: a second one exits at once)."""
    if not idle_minutes():
        return
    subprocess.Popen([sys.executable, "-P", "-m", "odw.image", "vm", "idle-stop"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _shell_open():
    r = subprocess.run(["pgrep", "-f", f"^([^ ]*/)?limactl shell {name()}( |$)"], capture_output=True)
    return r.returncode == 0


def remaining(now=None):
    """Seconds until the VM counts as idle: 0 when it is idle now. A build or a shell keeps it busy for one more
    idle period, after which the watcher looks again."""
    window = idle_minutes() * 60
    if profiles.building() or _shell_open():
        return window
    try:
        age = (now or time.time()) - stamp().stat().st_mtime
    except FileNotFoundError:
        return 0
    return max(window - age, 0)


def _locked(lock):
    """Take the watcher lock: a folder holding the watcher's pid; one whose watcher died is taken over."""
    try:
        lock.mkdir(parents=True)
    except FileExistsError:
        try:
            os.kill(int((lock / "pid").read_text()), 0)
            return False
        except (OSError, ValueError):
            pass
    (lock / "pid").write_text(str(os.getpid()))
    return True


def idle_stop(sleep=time.sleep):
    if not idle_minutes():
        return 0
    lock = profiles.cache_dir() / f"{name()}.idle-watch"
    if not _locked(lock):
        return 0
    try:
        while status() == "Running":
            wait = remaining()
            if wait <= 0:
                _lima("stop", name(), check=False)
                return 0
            sleep(wait + 1)
    finally:
        shutil.rmtree(lock, ignore_errors=True)
    return 0


def shell(args):
    used()
    up()
    watch()
    try:
        return subprocess.run(["limactl", "shell", name(), "--", *args]).returncode
    finally:
        used()
