"""odw stackup: layer stack and impedance-controlled trace geometry of a PCB.

Usage:
    odw stackup stack    STACKUP.toml [--json]
    odw stackup design   STACKUP.toml [--only CLASS]... [--json]
    odw stackup check    STACKUP.toml [--only CLASS]... [--json] [--no-corners]
    odw stackup validate [--json]
    odw stackup coupling STACKUP.toml [--json]
    odw stackup loss     STACKUP.toml [--only CLASS]... [--json]
    odw stackup conductor STACKUP.toml [--json]
    odw stackup explore  EXPLORE.toml [--csv OUT.csv] [--json] [--set KEY=VALUE]...
    odw stackup pdn      PDN.toml [--json]

stack     prints the layer table: z positions, total thickness (laminate and finished), and the
          [[distance]] and [thickness] checks of the file.
design    solves each [[class]] for its target: the free dimension named by `solve` ("width",
          or "gap" for a pair) is searched with the others fixed; prints the geometry to record.
check     recomputes every class at its recorded geometry: nominal impedance within
          target +- design_window_pct (default 2 %), the recorded z_ohm not stale (0.5 ohm),
          and the fab corners ([tolerance]) inside target +- tolerance_pct (a corner outside is
          reported as a warning, not a failure, since the fab trims widths to its coupon).
coupling  solves each [[coupling]] case: two traces on two routing layers between the same pair of
          reference planes (a dual stripline), at a lateral offset; reports each trace's
          impedance with the other present and the near-end (backward) crosstalk coefficient.
loss      conductor loss of each [[class]] at its recorded geometry (Wheeler's incremental-inductance
          rule, smooth copper) and dielectric loss for each [loss] tan_delta, per 100 mm.
conductor sizes each [[conductor]] (supply and return copper) by the IPC-2221B design equation:
          the width a current needs at its temperature rise, and at the recorded width the rise,
          resistance and drop over length_mm; fails when the recorded width is narrower.
explore   enumerates candidate stackups of a zoned board (tools/stackup/explore.py) and ranks them;
          [[variant]] tables run several sets of constraints in one matrix.
pdn       a lumped PDN model per rail and plane geometry (tools/stackup/pdn.py): |Z(f)| against
          the rail's target impedance, to size the plane-to-ground distance.
validate  runs the solver against closed forms: Cohn's exact stripline and Hammerstad-Jensen
          microstrip (as in Wadell), plus IPC-2141A for comparison.

STACKUP.toml format: docs/specs/stackup-method.md in toolkit-hardware.
Exit status: 0 pass, 1 a check failed, 2 usage or file error.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

# The model (stackmodel), the computations on it (stackcheck, lossmodel), each command's report (stackreport); this
# file is the command line.
from stackmodel import MISSING, StackupError, load  # noqa: E402


def _parser():
    ap = argparse.ArgumentParser(prog="odw stackup", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("stack", "design", "check", "loss", "conductor"):
        p = sub.add_parser(name)
        p.add_argument("file")
        p.add_argument("--json", action="store_true")
        if name in ("design", "check", "loss"):
            p.add_argument("--only", action="append", default=[])
        if name == "check":
            p.add_argument("--no-corners", action="store_true")
    p = sub.add_parser("validate")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("coupling")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("explore")
    p.add_argument("file")
    p.add_argument("--csv")
    p.add_argument("--json", action="store_true")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="override a number of the file, e.g. thickness.min_mm=0.95 (sensitivity runs)")
    p = sub.add_parser("pdn")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    return ap


def main(argv=None):
    args = _parser().parse_args(argv)
    if MISSING is not None:
        print(f"odw stackup: error env.missing: {MISSING}\n  hint: the solver runs in tools/stackup's locked "
              "environment\n  fix: odw stackup " + " ".join(argv if argv is not None else sys.argv[1:]),
              file=sys.stderr)
        return 2

    if args.cmd == "pdn":
        import pdn
        try:
            return pdn.main(args)
        except pdn.PdnError as e:
            print(f"odw stackup pdn: {e}", file=sys.stderr)
            return 2

    if args.cmd == "explore":
        import explore
        try:
            return explore.main(args)
        except explore.ExploreError as e:
            print(f"odw stackup explore: {e}", file=sys.stderr)
            return 2

    import stackreport  # here: it needs the solver's environment, which MISSING has just confirmed
    try:
        if args.cmd == "validate":
            return stackreport.cmd_validate(args)
        doc, layers = load(args.file)
        return stackreport.FILE_COMMANDS[args.cmd](args, doc, layers)
    except StackupError as e:
        print(f"odw stackup: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
