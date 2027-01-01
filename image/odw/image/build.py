"""Build one Blackbird OS image profile with mkosi in the build VM, passing it its inputs from other repositories."""
import pathlib
import shlex
import subprocess
import sys

from odw import clikit

from . import profiles, vm

def check_fonts(fonts):
    """Every .otf of the fonts folder is a font, not a Git LFS pointer."""
    ui = fonts.parent.parent
    for f in sorted(fonts.glob("*.otf")):
        with open(f, "rb") as fh:
            if fh.read(4) != b"OTTO":
                raise clikit.CliError("fonts.not_fonts", f"{f} is not a font",
                                      "the fonts are Git LFS objects; a checkout without them has pointers",
                                      f"git -C {ui} lfs pull")


def dev_key_tree():
    """The development key's image tree, read by the layout `opendap dev-key` keeps and documents (host CLI spec §5):
    $XDG_DATA_HOME/opendap/dev-ssh/tree, holding root/.ssh/authorized_keys. A maintainer tool may use the developer
    tool, never the reverse; this one only reads the shared layout and never makes the key, so a missing tree fails,
    dry run or not (a dry run checks the inputs), with the command that makes it."""
    tree = profiles.data_dir() / "dev-ssh" / "tree"
    if not (tree / "root" / ".ssh" / "authorized_keys").is_file():
        raise clikit.CliError("dev_key.missing", f"no development key tree at {tree}",
                              "images for the virtual board carry the development key; opendap makes it and its tree",
                              "opendap dev-key create")
    return tree


def mkosi_args(profile, bsp=None, dry_run=False):
    """The mkosi options that pass `profile` its inputs: the development key tree (only with the profile's own BSP),
    the BSP (--bsp, else the profile's) and the fonts, as blackbird's os/image/profiles.toml says."""
    profiles.profile_dir(profile)
    want = profiles.inputs(profile)
    args = []
    default_bsp = profiles.blackbird_dir(want["bsp"]).resolve() if want["bsp"] else None
    bsp_dir = pathlib.Path(bsp).resolve() if bsp else default_bsp
    # The development key opens root SSH: it goes only into an image for the profile's own board (the virtual
    # board), never into one built with another board's BSP.
    if want["dev_key"] and bsp_dir == default_bsp:
        args.append(f"--extra-tree={dev_key_tree()}")
    if bsp_dir:
        if not (bsp_dir / "mkosi.conf").is_file():
            raise clikit.CliError("image.bsp_invalid", f"{bsp_dir} is not a board support package (no mkosi.conf)",
                                  "a BSP is a mkosi config directory (component export contract)",
                                  f"ls {bsp_dir}", status=2)
        args.append(f"--include={bsp_dir}")
    if want["fonts"]:
        fonts = profiles.blackbird_dir(want["fonts"])
        check_fonts(fonts)
        args.append(f"--extra-tree={fonts}:/usr/share/fonts/blackbird")
    return args


def build(profile, bsp=None, dry_run=False):
    """Build `profile`; returns its output path. While it builds, <output>.building marks it."""
    args = mkosi_args(profile, bsp, dry_run)
    image = profiles.image_dir()
    out = profiles.output(profile)
    cmd = ["sudo", "mkosi", "-C", str(image), f"--profile={profile}", *args, "-f", "build"]
    if dry_run:
        print(f"{profiles.TOOL}: would start the build VM {vm.name()} if it is not running", file=sys.stderr)
        print(f"{profiles.TOOL}: would build {profile}: {shlex.join(cmd[1:])}", file=sys.stderr)
        print(f"{profiles.TOOL}: would write {out}", file=sys.stderr)
        return out
    vm.used()
    vm.up()
    vm.watch()
    marker = pathlib.Path(f"{out}.building")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    try:
        r = subprocess.run(["limactl", "shell", vm.name(), "--", *cmd], stdout=sys.stderr)
    finally:
        marker.unlink(missing_ok=True)
        vm.used()
    if r.returncode:
        raise clikit.CliError("image.build_failed", f"mkosi could not build {profile}", "its output above says why",
                              f"odw image vm shell -- sudo mkosi -C {image} --profile={profile} summary")
    return out
