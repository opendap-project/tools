"""Where an image profile's definition and output are, and what it takes from other repositories.

The output's name comes from the profile's own mkosi.conf (`Output=`, `Format=`, `CompressOutput=`), and its
inputs from blackbird's os/image/profiles.toml, the table the developers' `opendap image build` reads too (HL-142):
the engine has no case per profile.
"""
import configparser
import os
import pathlib

from odw import clikit, workspace

TOOL = "odw image"
# The file name mkosi gives each format's output: its suffix, and whether CompressOutput= (zstd by default for
# these) adds .zst. Formats that make a folder have no suffix.
FORMATS = {"disk": (".raw", False), "tar": (".tar", True), "cpio": (".cpio", True), "uki": (".efi", False),
           "esp": (".raw", False), "oci": ("", False), "directory": ("", False), "sysext": (".raw", False),
           "confext": (".raw", False), "portable": (".raw", False)}
OFF = {"no", "false", "0", "none"}
# Profiles that were renamed (blackbird os ADR 0014: profiles are output formats only). Refused with the new name,
# never aliased: an older blackbird checkout still has the old folder but no inputs for it here, and building it
# would silently leave out the board support package and the development key.
RENAMED = {"qemu": "disk"}
DEFAULT = "disk"


def blackbird_dir(folder):
    """A folder of the blackbird root (os, ui, emulator): ODAP_BLACKBIRD_DIR, else blackbird's row in the workspace manifest."""
    root = workspace.repo_dir("blackbird")
    if not root:
        raise clikit.CliError("repo.not_found", "no blackbird checkout",
                              "set ODAP_BLACKBIRD_DIR, or add blackbird to the workspace (its manifest.toml [[repository]])",
                              "scripts/bootstrap.sh (workspace root)", status=2)
    d = pathlib.Path(root) / folder
    if not d.is_dir():
        raise clikit.CliError("repo.not_found", f"{root} has no {folder}/ folder",
                              "point ODAP_BLACKBIRD_DIR at a blackbird checkout", "unset ODAP_BLACKBIRD_DIR", status=2)
    return d


def image_dir():
    return blackbird_dir("os") / "image"


def output_dir():
    return image_dir() / "mkosi.output"


def profile_dir(profile):
    if profile in RENAMED:
        raise renamed(profile, RENAMED[profile])
    d = image_dir() / "mkosi.profiles" / profile
    if not profile or "/" in profile or profile.startswith(".") or not d.is_dir():
        raise clikit.CliError("image.no_profile", f"no profile {profile} in {d.parent}",
                              "a profile is a folder of mkosi.profiles", f"ls {d.parent}", status=2)
    return d


def renamed(old, new):
    return clikit.CliError("image.profile_renamed", f"the profile {old} is now {new} (blackbird os ADR 0014)",
                           "profiles name output formats only; the device comes from the board support package",
                           f"odw image build {new}", status=2)


def _conf(profile):
    """The [Output] keys of the profile's mkosi.conf (later files win, as mkosi reads them)."""
    d = profile_dir(profile)
    keys = {}
    for f in [d / "mkosi.conf", *sorted((d / "mkosi.conf.d").glob("*.conf"))]:
        if not f.is_file():
            continue
        p = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",))
        p.optionxform = str
        p.read_string(f.read_text())
        if p.has_section("Output"):
            keys.update(p["Output"])
    return keys


def output(profile):
    """The output path of `profile`, named from its mkosi.conf."""
    keys = _conf(profile)
    name = keys.get("Output")
    fmt = keys.get("Format", "disk")
    if not name or fmt not in FORMATS:
        raise clikit.CliError("image.profile_invalid",
                              f"profile {profile}: mkosi.conf needs Output= and a known Format= (has {fmt!r})",
                              f"formats: {', '.join(sorted(FORMATS))}",
                              f"$EDITOR {profile_dir(profile) / 'mkosi.conf'}", status=2)
    suffix, compressed = FORMATS[fmt]
    if compressed and keys.get("CompressOutput", "zstd").strip().lower() not in OFF:
        suffix += ".zst"
    return output_dir() / f"{name}{suffix}"


def table():
    """blackbird's table of the profiles' inputs, os/image/profiles.toml (opendap.image-profiles/v1)."""
    return image_dir() / "profiles.toml"


def inputs(profile):
    """{bsp, dev_key, fonts} for `profile` from blackbird's profiles.toml: paths in the blackbird root, or None."""
    if profile in RENAMED:
        raise renamed(profile, RENAMED[profile])
    t = table()
    if not t.is_file():
        # A blackbird checkout from before the table moved there (HL-142): building would drop every input.
        raise clikit.CliError("image.profiles_missing", f"no {t}",
                              "this blackbird checkout is older than its profiles' inputs table",
                              f"git -C {t.parents[2]} pull", status=2)
    listed = clikit.load_toml(t, "image.profiles_invalid").get("profile", {})
    if profile not in listed:
        # A profile folder without its row: building it would drop the board support package and the development
        # key without a word (an image that boots and refuses SSH).
        raise clikit.CliError("image.profile_unknown",
                              f"the profile {profile} has no row in {t}",
                              f"without its row, {profile} would build without its board support package, "
                              "development key and fonts",
                              f"add [profile.{profile}] to {t}", status=2)
    row = listed[profile]
    return {"bsp": row.get("bsp"), "dev_key": bool(row.get("dev_key")), "fonts": row.get("fonts")}


def building(profile=None):
    """True when an output (of `profile`, or any) has its .building marker."""
    if profile:
        return pathlib.Path(f"{output(profile)}.building").exists()
    return any(output_dir().glob("*.building")) if output_dir().is_dir() else False


def data_dir():
    return pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local/share") / "opendap"


def cache_dir():
    return pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache") / "opendap"
