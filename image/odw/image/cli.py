"""odw image's command line: build, path and vm over the engine modules."""
import json
import pathlib
import sys

from odw import clikit

from . import build as build_mod
from . import profiles, vm

TOOLS_TOML = pathlib.Path(__file__).resolve().parents[2] / "tools.toml"
EXAMPLES = ["odw image build disk --dry-run", "odw image path disk --json", "odw image vm status --json"]
EPILOG = """\
build   build PROFILE (default disk) with mkosi in the build VM; prints the output's path. While it builds, the
        output has a <output>.building marker next to it. The profile's inputs from other repositories come from
        blackbird's os/image/profiles.toml (board support package, development key, fonts); --bsp PATH replaces it
path    the output of PROFILE, named from its mkosi.conf (blackbird os/image/mkosi.output/)
vm      the build VM (Lima, created on first use from env/build-vm.yaml): start, stop, status, shell [-- CMD],
        idle-stop. It stops itself after ODAP_BUILD_VM_IDLE minutes (default 10, 0: never) with no build and no
        shell open; idle-stop is that watcher, which build, start and shell launch in the background

--dry-run: build, vm start and vm stop check their inputs, name what they would run and change nothing.
--json: path prints opendap.image-output/v1, vm status opendap.build-vm/v1; errors print opendap.error/v1.
Environment: ODAP_BUILD_VM (default blackbird-os-build), ODAP_BUILD_VM_IDLE, ODAP_<REPO>_DIR.
"""
VM_VERBS = ("start", "stop", "status", "shell", "idle-stop")


def parser():
    import argparse
    ap = clikit.Parser(prog=profiles.TOOL, summary=clikit.summary("image", TOOLS_TOML), examples=EXAMPLES,
                       epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("build", "path", "vm"), metavar="build|path|vm")
    ap.add_argument("arg", nargs="?", help="the profile (build, path) or the vm command")
    ap.add_argument("--bsp", metavar="PATH", help="build: the board support package to include")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    return ap


def _say(what):
    print(f"{profiles.TOOL}: {what}", file=sys.stderr)


def run(argv):
    # `vm shell` passes everything after it (after an optional --) to the VM.
    rest = []
    if len(argv) >= 2 and argv[:2] == ["vm", "shell"]:
        argv, rest = argv[:2], argv[2:]
        rest = rest[1:] if rest[:1] == ["--"] else rest
    a = parser().parse_args(argv)
    if a.command == "build":
        out = build_mod.build(a.arg or profiles.DEFAULT, a.bsp, a.dry_run)
        if not a.dry_run:
            print(out)
        return 0
    if a.command == "path":
        profile = a.arg or profiles.DEFAULT
        out = profiles.output(profile)
        if a.json:
            print(json.dumps({"schema": "opendap.image-output/v1", "profile": profile, "path": str(out),
                              "exists": out.exists(), "building": profiles.building(profile)}))
        else:
            print(out)
        return 0
    verb = a.arg or "status"
    if verb not in VM_VERBS:
        raise clikit.CliError("input.invalid", f"unknown vm command {verb} ({', '.join(VM_VERBS)})",
                              f"the usage is in {profiles.TOOL} --help", f"{profiles.TOOL} --help", status=2)
    if verb == "status":
        st = vm.status()
        print(json.dumps({"schema": "opendap.build-vm/v1", "vm": vm.name(), "status": st}) if a.json else st)
        return 0
    if verb in ("start", "stop") and a.dry_run:
        _say(f"would {verb} {vm.name()} ({vm.status()})")
        return 0
    if verb == "start":
        vm.used()
        vm.up()
        vm.watch()
        return 0
    if verb == "stop":
        vm.stop()
        return 0
    if verb == "shell":
        return vm.shell(rest)
    return vm.idle_stop()


def main(argv=None):
    return clikit.main(profiles.TOOL, run, argv)
