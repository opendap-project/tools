"""The board DRC engine of the kicad-drc hook (hooks/kicad-check.py drc): kicad-cli's arguments for a DRC with
schematic parity that fails on errors, and the violations of its JSON report (violations, unconnected items,
schematic parity). Python 3.9, standard library only."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

COMMAND = ["pcb", "drc", "--schematic-parity", "--severity-error", "--exit-code-violations"]
SECTIONS = ("violations", "unconnected_items", "schematic_parity")


def found(report):
    """[("", violation)] of a kicad-cli pcb drc JSON report: a board has no sheets."""
    return [("", v) for key in SECTIONS for v in report.get(key, [])]
