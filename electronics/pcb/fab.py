"""The engine of `odw pcb fab` (HL-125, HL-27): a fab and assembly package for one KiCad project, built locally.

The usage is HELP below (odw pcb fab --help). Each step runs as the shell script ran it: a command whose failure
stopped the script stops the engine with that command's exit status, and the steps whose failure only warned
(STEP, IPC-2581, the interactive BOM) or was ignored (the flex table) still do. ERC and DRC run through
hooks/kicad-check.sh, the kicad-erc and kicad-drc hooks' engine; the board steps through pcb/fab/ (board.py with
KiCad's Python, notes.py, stackdraw.py) and the flex gate through pcb/flexfab.py. Messages carry the command's name,
`odw pcb fab`. Python 3.11 or later, standard library only.
"""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

import datetime
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

HELP = """Build a fab + assembly package for one KiCad project, locally.
Usage: odw pcb fab PROJECT.kicad_pro [--out DIR] [--skip-checks] [--json] [--variant NAME]
                       [--stackup STACKUP.toml] [--notes FAB-NOTES.toml] [--title TEXT] [--panel PANEL.toml]
                       [--consign CONSIGNMENT.toml --house HOUSE.toml --boards N]
       odw pcb fab PROJECT.kicad_pro --check | --dry-run
Output (default): <project dir>/fab/<name>-<git describe>/  (fab/ is never committed)
--check (or --dry-run) runs only the checks the package needs (the project's files, ERC, DRC and the drill
gate) and writes nothing. The drill gate (O-04, pcb/fab/drillpairs.py) needs a drill file for every via layer
pair besides the through pair (each laser, blind or buried pair the board's vias use).
--json prints opendap.fab-package/v1 (name, revision, out, files) on stdout and the
progress on stderr. ERC and DRC run through ../hooks/kicad-check.sh, the kicad-erc and kicad-drc hooks' engine.
Flex mode (RFC 0023 §4): when <project>.craft.toml says process = "flex" or "rigid-flex", the checks add
pcb/flexfab.py's fab gate (role layers named, bend areas named, fab notes, the fab's coverlay expansion) and
the package adds a Gerber per flex role layer in use (stiffeners, bend lines, shield film), the flex drawing
(outline, dimensions, stiffeners and bend lines) and the flex fabrication table (layers, stiffeners, bends).
Board steps (pcb/fab/): the paste layers are replotted from a copy of the board without the paste of the
parts not fitted in --variant (the base population without it), with KiCad's Python (board.py), which also
writes the board facts; <name>-fab-notes.md comes from those facts, --notes, --stackup and, for a flex, the
flex document (notes.py); --stackup also draws <name>-stackup.svg and .pdf (stackdraw.py, titled --title).
--variant also selects the variant of the Gerbers' fab layers, the pick-and-place and the BOM.
Interchange files: <name>.step and <name>.xml (IPC-2581) warn when they fail; <name>.d356, the IPC-D-356
netlist a fab's bare-board net test (opens and shorts) reads, stops the package when it fails.
--consign (with --house and --boards) adds <name>-consignment.csv: the BOM lines the board supplies itself, with
the house's published attrition for --boards boards (pcb/fab/consign.py): parts and quantities only.
--panel adds the board's production panel (odw pcb panel, pcb/panel/panel.py, KiKit): <out>/panel/ with the panel
board and its Gerbers and drill files, after its matrix's checks pass.
Example: odw pcb fab hardware/board.kicad_pro --check
Exit status: 0 package written (or checks pass), 1 a check or an export failed, 2 usage error.
"""
ME = "odw pcb fab"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # electronics/ (this file is pcb/fab.py)
ROLES = re.compile(r"^([FB]\.Stiffener\.(PI|FR4|Steel)|Bend\.Lines|[FB]\.Shield)$")
VALUED = ("--out", "--variant", "--stackup", "--notes", "--title", "--consign", "--house", "--boards", "--panel")
NEEDS = {"--out": "a DIR", "--variant": "a NAME", "--stackup": "a FILE", "--notes": "a FILE", "--title": "a TEXT",
         "--consign": "a FILE", "--house": "a FILE", "--boards": "a NUMBER", "--panel": "a FILE"}


class Stop(Exception):
    """Ends the run with an exit status, as the script's `exit` and `set -e` did."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


def usage(msg):
    sys.stderr.write(f"{ME}: error input.invalid: {msg}\n  hint: the usage is in {ME} --help\n  fix: {ME} --help\n")
    raise Stop(2)


def fail(msg, status=1):
    sys.stderr.write(msg + "\n")
    raise Stop(status)


def say(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def jstr(lines):
    """The lines as JSON strings joined by ", ": control characters but tab dropped, then backslash, quote and tab
    escaped (the script's jstr)."""
    out = []
    for line in lines:
        line = re.sub(r"[\x00-\x08\x0b-\x1f]", "", line)
        out.append('"' + line.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t") + '"')
    return ", ".join(out)


def logical_pwd():
    """The shell's `pwd`: $PWD when it names the current folder, else the physical path."""
    pwd = os.environ.get("PWD")
    try:
        if pwd and os.path.isabs(pwd) and os.path.samefile(pwd, "."):
            return pwd
    except OSError:
        pass
    return os.getcwd()


def parse(argv):
    o = {"pro": "", "out": "", "skip": False, "check": False, "json": False, "variant": "", "stackup": "",
         "notes": "", "title": "", "consign": "", "house": "", "boards": "", "panel": ""}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            sys.stdout.write(HELP)
            raise Stop(0)
        if a in VALUED:
            if i + 1 >= len(argv):
                usage(f"{a} needs {NEEDS[a]}")
            o[a[2:]] = argv[i + 1]
            i += 2
            continue
        flags = {"--skip-checks": "skip", "--check": "check", "--dry-run": "check", "--json": "json"}
        if a in flags:
            o[flags[a]] = True
        elif a.startswith("-"):
            usage(f"unknown flag {a}")
        else:
            o["pro"] = a
        i += 1
    return o


def run(argv, log=None, check=True, **kw):
    """One command; `log` appends its stdout and stderr to the package's kicad-cli.log. A failure stops the run with
    the command's status when `check` (the script's set -e); returns the status otherwise."""
    if log:
        with open(log, "a") as fh:
            rc = subprocess.run(argv, stdout=fh, stderr=subprocess.STDOUT, **kw).returncode
    else:
        rc = subprocess.run(argv, **kw).returncode
    if rc and check:
        raise Stop(rc)
    return rc


def capture(argv):
    """(status, stdout without its trailing newlines), stderr passed through: the script's $(...)."""
    r = subprocess.run(argv, stdout=subprocess.PIPE, text=True)
    return r.returncode, r.stdout.rstrip("\n")


class Project:
    """The project's paths and the tools the package runs, resolved as the script resolved them."""

    def __init__(self, o):
        pwd = logical_pwd()
        self.dir = os.path.normpath(os.path.join(pwd, os.path.dirname(o["pro"]) or "."))
        base = os.path.basename(o["pro"])
        self.name = base[:-len(".kicad_pro")] if base.endswith(".kicad_pro") and base != ".kicad_pro" else base
        self.pcb = os.path.join(self.dir, self.name + ".kicad_pcb")
        self.sch = os.path.join(self.dir, self.name + ".kicad_sch")
        app = os.environ.get("KICAD_APP") or "/Applications/KiCad/KiCad.app"
        self.cli = os.environ.get("KICAD_CLI") or f"{app}/Contents/MacOS/kicad-cli"
        self.kpy = (os.environ.get("KICAD_PYTHON")
                    or f"{app}/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
        if not os.access(self.cli, os.X_OK):
            self.cli = shutil.which("kicad-cli") or ""
        r = subprocess.run(["git", "-C", self.dir, "describe", "--tags", "--always", "--dirty"],
                           capture_output=True, text=True)
        self.rev = r.stdout.rstrip("\n") if r.returncode == 0 else "untracked"
        self.py3 = os.environ.get("ODAP_PYTHON") or os.environ.get("ODAPKIT_PYTHON3") or "python3"
        self.check = os.path.join(HERE, "hooks", "kicad-check.sh")
        self.flexfab = os.path.join(HERE, "pcb", "flexfab.py")
        self.variant = ["--variant", o["variant"]] if o["variant"] else []

    def flex(self, *args):
        return [self.py3, "-P", self.flexfab, self.pcb, *args]


def setup(p):
    """The libs pin (ODAP_LIBS_DIR) and the process of the craft configuration; True for a flex or rigid-flex."""
    rc, libs = capture([p.py3, "-P", os.path.join(HERE, "pcb", "consumes.py"), "libs-dir", p.pcb])
    if rc:
        raise Stop(1)
    if libs:
        os.environ["ODAP_LIBS_DIR"] = libs
    rc, process = capture(p.flex("--process"))
    if rc:
        fail(f"{ME}: cannot read the process from {p.name}.craft.toml")
    return process in ("flex", "rigid-flex")


def checks(p, flex):
    """ERC, DRC and the flex fab gate (every board goes through it: a rigid board that draws on a flex role layer
    fails it too)."""
    say("== ERC / DRC")
    run([p.check, "erc", p.sch])
    run([p.check, "drc", p.pcb])
    if flex:
        say("== Flex fab gate (RFC 0023)")
    if subprocess.run(p.flex("--table"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        return
    r = subprocess.run(p.flex("--errors"), stdout=subprocess.PIPE, text=True)
    for line in r.stdout.splitlines():
        sys.stderr.write("  " + line + "\n")
    fail(f"{ME}: the flex fab gate failed; see the items above (odw craft check runs the full flex checks)")


def gerbers(p, out, log, flex):
    """The Gerbers and drill, and for a flex its role layers in use, drawing and table."""
    say("== Gerbers and drill")
    run([p.cli, "pcb", "export", "gerbers", *p.variant, "--output", f"{out}/gerbers/", p.pcb], log)
    run([p.cli, "pcb", "export", "drill", "--output", f"{out}/gerbers/", "--format", "excellon", "--excellon-units",
         "mm", "--generate-map", "--map-format", "pdf", p.pcb], log)
    if not flex:
        return
    say("== Flex layers, drawing and table")
    roles = ",".join(subprocess.run(p.flex("--layers"), stdout=subprocess.PIPE, text=True).stdout.splitlines())
    if roles:
        # One Gerber per role layer, named after the layer (<name>-B_Stiffener_PI.gbr); a separate folder keeps
        # the main export's job file whole.
        run([p.cli, "pcb", "export", "gerbers", "--layers", roles, "--output", f"{out}/flex-layers/", p.pcb], log)
        moved = glob.glob(f"{out}/flex-layers/*.gbr")
        if moved and run(["mv", *moved, f"{out}/gerbers/"], check=False) == 0:
            shutil.rmtree(f"{out}/flex-layers", ignore_errors=True)
        roles = "," + roles
    # An enabled role layer with nothing on it would reach the fab as an empty Gerber: leave it out. Only the
    # fixed role names of craft/rules.toml (CRAFT-201) come back, one per line.
    for empty in subprocess.run(p.flex("--empty-roles"), stdout=subprocess.PIPE, text=True).stdout.splitlines():
        if ROLES.match(empty):
            path = f"{out}/gerbers/{p.name}-{empty.replace('.', '_')}.gbr"
            if os.path.lexists(path):
                os.remove(path)
        else:
            sys.stderr.write(f"{ME}: unexpected role {empty}\n")
    run([p.cli, "pcb", "export", "pdf", "--layers", f"Edge.Cuts,User.Drawings{roles}", "--include-border-title",
         "--scale", "0", "--mode-single", "--output", f"{out}/{p.name}-flex-drawing.pdf", p.pcb], log)
    with open(f"{out}/{p.name}-flex-table.txt", "w") as fh:
        subprocess.run(p.flex("--table"), stdout=fh)


def drill_pairs(p):
    """The board's via layer pairs besides the through pair, read from its file (pcb/fab/drillpairs.py)."""
    sys.path.insert(0, os.path.join(HERE, "pcb", "fab"))
    import drillpairs
    with open(p.pcb, encoding="utf-8", errors="replace") as fh:
        vias = drillpairs.board_vias(fh.read())
    return drillpairs, vias, drillpairs.pairs(vias, 2)


def drill_gate(p, drill_dir):
    """O-04: one drill file per via layer pair that is not the through pair."""
    dp, vias, pairs = drill_pairs(p)
    if not pairs:
        return
    files = os.listdir(drill_dir) if os.path.isdir(drill_dir) else []
    short = dp.missing(p.name, vias, 2, files)
    if short:
        fail(f"{ME}: no drill file for the via layer pair(s) " + ", ".join(f"{a}-{b}" for a, b in short))
    say(f"== Drill files: {len(pairs)} layer pair(s) besides the through holes, each with its file")


def drill_check(p):
    """--check: for a board with vias besides the through pair, a drill export into a scratch folder, then the
    drill gate."""
    if not drill_pairs(p)[2]:
        return
    work = tempfile.mkdtemp()
    try:
        run([p.cli, "pcb", "export", "drill", "--output", f"{work}/drill/", "--format", "excellon",
             "--excellon-units", "mm", p.pcb], os.path.join(work, "kicad-cli.log"))
        drill_gate(p, os.path.join(work, "drill"))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def paste(p, out, log, work):
    """The paste layers replotted without the parts not fitted, and the board facts (board.py, KiCad's Python)."""
    say("== Paste without the parts not fitted, board facts")
    # KiCad's Python is 3.9 (no -P): -I keeps the script's folder and the user's site out of sys.path.
    if run([p.kpy, "-I", os.path.join(HERE, "pcb", "fab", "board.py"), p.pcb, work, *p.variant], log, check=False):
        fail(f"{ME}: the board step failed with KiCad's Python ({p.kpy}); see {log}")
    # Same naming as the main export (KiCad's default extensions): the two files replace its paste layers.
    run([p.cli, "pcb", "export", "gerbers", "--layers", "F.Paste,B.Paste", "--output", f"{work}/paste/",
         f"{work}/{p.name}.kicad_pcb"], log)
    for side in ("F", "B"):
        pattern = f"{work}/paste/{p.name}-{side}_Paste.*"
        for f in sorted(glob.glob(pattern)) or [pattern]:
            if not os.path.isfile(f"{out}/gerbers/{os.path.basename(f)}"):
                fail(f"{ME}: unexpected paste file {f}")
            os.replace(f, f"{out}/gerbers/{os.path.basename(f)}")  # mv: it replaces the main export's file
    run(["zip", "-q", "-r", f"../{p.name}-gerbers.zip", "."], cwd=f"{out}/gerbers")


def assembly(p, out, log):
    """Pick and place, the BOM (with a warning for lines without Manufacturer or MPN), the documents and 3D."""
    say("== Pick and place")
    run([p.cli, "pcb", "export", "pos", *p.variant, "--format", "csv", "--units", "mm", "--side", "both",
         "--exclude-dnp", "--output", f"{out}/{p.name}-pos.csv", p.pcb], log)
    say("== BOM")
    bom = f"{out}/{p.name}-bom.csv"
    run([p.cli, "sch", "export", "bom", *p.variant, "--exclude-dnp",
         "--fields", "Reference,${QUANTITY},Value,Footprint,Manufacturer,MPN,Distributor PN",
         "--labels", "Designator,Quantity,Value,Package,Manufacturer,Manufacturer Part Number,Distributor Part Number",
         "--group-by", "Value,Footprint,MPN", "--output", bom, p.sch], log)
    with open(bom, encoding="utf-8", errors="replace", newline="") as fh:
        lines = fh.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # awk reads no record after the last newline
    rows = [line.split('","') for line in lines[1:]]
    if any(len(r) < 6 or r[5] == "" or r[4] == "" for r in rows):
        sys.stderr.write("WARNING: some BOM lines have no Manufacturer or MPN; turn-key assembly needs both.\n")
    say("== Documents and 3D")
    run([p.cli, "sch", "export", "pdf", "--output", f"{out}/{p.name}-schematic.pdf", p.sch], log)
    run([p.cli, "pcb", "export", "pdf", "--layers", "F.Fab,Edge.Cuts", "--mode-single", "--output",
         f"{out}/{p.name}-assembly-top.pdf", p.pcb], log)
    run([p.cli, "pcb", "export", "pdf", "--layers", "B.Fab,Edge.Cuts", "--mode-single", "--mirror", "--output",
         f"{out}/{p.name}-assembly-bottom.pdf", p.pcb], log)
    for argv, warn in interchange(p, out):
        if warn is None:
            run(argv, log)
        elif run(argv, log, check=False):
            sys.stderr.write("WARNING: %s\n" % warn)


def interchange(p, out):
    """The interchange exports: [(argv, warning)], a warning when a failure only warns, None when it stops the
    package. The IPC-D-356 netlist is what a fab's bare-board net test reads (opens and shorts against our
    netlist), so it is required; STEP and IPC-2581 warn."""
    return [([p.cli, "pcb", "export", "step", "--output", f"{out}/{p.name}.step", p.pcb],
             "STEP export failed (missing 3D models?)"),
            ([p.cli, "pcb", "export", "ipc2581", "--output", f"{out}/{p.name}.xml", p.pcb], "IPC-2581 export failed"),
            ([p.cli, "pcb", "export", "ipcd356", "--output", f"{out}/{p.name}.d356", p.pcb], None)]


def consignment(p, o, out):
    """<name>-consignment.csv from the package's BOM, when --consign is given (pcb/fab/consign.py)."""
    if not o["consign"]:
        return
    say("== Consignment list")
    run([sys.executable, os.path.join(HERE, "pcb", "fab", "consign.py"), f"{out}/{p.name}-bom.csv", o["consign"],
         o["house"], "--boards", o["boards"], "--out", f"{out}/{p.name}-consignment.csv"])


def documents(p, o, out, log, work, flex):
    """The fab notes, the stack-up drawing and the interactive HTML BOM."""
    say("== Fab notes and stack-up")
    if o["stackup"]:
        with open(log, "a") as fh:
            rc = subprocess.run([p.py3, "-P", os.path.join(HERE, "pcb", "fab", "stackdraw.py"), o["stackup"],
                                 f"{out}/{p.name}-stackup.svg", "--title", o["title"] or p.name], stdout=fh).returncode
        if rc:
            raise Stop(rc)
    extra = []
    if flex:
        flexdoc = f"{work}/flex.json"
        with open(flexdoc, "w") as fh:
            subprocess.run(p.flex(), stdout=fh)
        extra = ["--flex", flexdoc]
    with open(f"{out}/{p.name}-fab-notes.md", "w") as fh:
        rc = subprocess.run([p.py3, "-P", os.path.join(HERE, "pcb", "fab", "notes.py"), "--facts",
                             f"{work}/board-facts.json", "--rev", p.rev,
                             *(["--notes", o["notes"]] if o["notes"] else []),
                             *(["--stackup", o["stackup"], "--stackup-file", f"{p.name}-stackup.svg"]
                               if o["stackup"] else []), *extra], stdout=fh).returncode
    if rc:
        raise Stop(rc)
    say("== Interactive HTML BOM")
    # -m puts the current folder on sys.path: run it from the package's private work folder.
    if run([p.kpy, "-m", "InteractiveHtmlBom.generate_interactive_bom", "--no-browser", "--dest-dir",
            os.path.abspath(out), "--name-format", "%f-ibom", p.pcb], os.path.abspath(log), check=False, cwd=work):
        sys.stderr.write("WARNING: Interactive HTML BOM failed (install it with env/setup.sh)\n")


def listed(out, *skip):
    """The package's files as `find . -type f` names them, sorted by sort(1) as the script sorted them."""
    names = [os.path.join(".", os.path.relpath(os.path.join(d, f), out)) for d, _, fs in os.walk(out) for f in fs
             if f not in skip]
    r = subprocess.run(["sort"], input="".join(n + "\n" for n in names), stdout=subprocess.PIPE, text=True)
    return r.stdout.splitlines()


def manifest(p, out):
    r = subprocess.run([p.cli, "version"], stdout=subprocess.PIPE, text=True)
    lines = [f"Fab package: {p.name}", f"Source revision: {p.rev}", f"KiCad: {r.stdout.rstrip(chr(10))}",
             "Generated: " + datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "",
             *listed(out, "MANIFEST.txt", "kicad-cli.log")]
    with open(f"{out}/MANIFEST.txt", "w") as fh:
        fh.write("\n".join(lines) + "\n")


def fresh(out):
    """An empty package folder at `out` with its gerbers/: what is there is removed as `rm -rf` removes it, a symlink
    as a link (never followed, a trailing slash included), and a path that is still there stops the run."""
    out = out.rstrip("/") or out
    if os.path.islink(out) or (os.path.lexists(out) and not os.path.isdir(out)):
        os.unlink(out)
    elif os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(f"{out}/gerbers")
    return out


def package(p, o, flex, out_fd):
    out = fresh(o["out"] or f"{p.dir}/fab/{p.name}-{p.rev}")
    log = f"{out}/kicad-cli.log"
    gerbers(p, out, log, flex)
    work = tempfile.mkdtemp()
    try:
        paste(p, out, log, work)
        drill_gate(p, f"{out}/gerbers")
        assembly(p, out, log)
        consignment(p, o, out)
        documents(p, o, out, log, work, flex)
        if o["panel"]:
            say("== Panel")
            run([sys.executable, os.path.join(HERE, "pcb", "panel", "panel.py"), o["panel"], "--check", "--build",
                 f"{out}/panel"])
        manifest(p, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say(f"== Package ready: {out}")
    if o["json"]:
        files = jstr(n[2:] for n in listed(out, "kicad-cli.log"))
        doc = (f'{{"schema": "opendap.fab-package/v1", "name": {jstr([p.name])}, "revision": {jstr([p.rev])}, '
               f'"out": {jstr([out])}, "files": [{files}]}}\n')
        os.write(out_fd, doc.encode())


def build(argv):
    o = parse(argv)
    if not os.path.isfile(o["pro"]):
        usage(f"no project file {o['pro'] or 'given'} (PROJECT.kicad_pro)")
    for f in (o["stackup"], o["notes"], o["consign"], o["house"], o["panel"]):
        if f and not os.path.isfile(f):
            usage(f"no file {f}")
    if o["consign"] and not (o["house"] and o["boards"].isdigit() and int(o["boards"]) > 0):
        usage("--consign needs --house FILE and --boards N (N >= 1)")
    for k in ("stackup", "notes", "consign", "house", "panel"):
        if o[k] and not o[k].startswith("/"):
            o[k] = f"{logical_pwd()}/{o[k]}"
    check = os.path.join(HERE, "hooks", "kicad-check.sh")
    if not os.access(check, os.X_OK):
        fail(f"{ME}: error repo.not_found: kicad-check.sh not found at {check}\n  hint: ERC and DRC run through the "
             f"electronics folder's hooks/kicad-check.sh\n  fix: git -C \"{HERE}\" status", 2)
    out_fd = 1
    if o["json"]:  # stdout carries only the document: the progress goes to stderr
        sys.stdout.flush()
        out_fd = os.dup(1)
        os.dup2(2, 1)
    p = Project(o)
    flex = setup(p)
    if o["check"]:
        if not (os.path.isfile(p.pcb) and os.path.isfile(p.sch)):
            fail(f"{ME}: {p.name} needs {p.name}.kicad_pcb and {p.name}.kicad_sch")
        checks(p, flex)
        drill_check(p)
        say(f"== Checks pass: {p.name} ({p.rev}); nothing written")
        return
    if not o["skip"]:
        checks(p, flex)
    else:
        p.rev += "-UNCHECKED"
        sys.stderr.write("WARNING: ERC/DRC skipped; the package is marked UNCHECKED.\n")
    package(p, o, flex, out_fd)


def main(argv):
    try:
        build(argv)
    except Stop as e:
        sys.stdout.flush()
        return e.status
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
