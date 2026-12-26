"""The schematic ERC engine of the kicad-erc hook (hooks/kicad-check.py erc): kicad-cli's arguments for an ERC that
fails on errors, and the violations of its JSON report, sheet by sheet. Python 3.9, standard library only."""

# SPDX-FileCopyrightText: 2026 The OpenDAP Project
# SPDX-License-Identifier: GPL-3.0-or-later

COMMAND = ["sch", "erc", "--severity-error", "--exit-code-violations"]


def found(report):
    """[(the sheet's path, violation)] of a kicad-cli sch erc JSON report."""
    return [(s.get("path", "/"), v) for s in report.get("sheets", []) for v in s.get("violations", [])]
