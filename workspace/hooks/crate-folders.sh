#!/bin/sh
# crate-folders (pre-commit, RFC 0022): every tracked Rust crate's folder is its name below its Cargo workspace's
# crate-prefix. The engine is odw crates' (workspace/odw/crates.py in this checkout), so a repository needs no odw on
# its PATH; Python 3.11 or later (tomllib).
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
# -P keeps the checked repository (the current folder) off the import path, and PYTHONPATH is this checkout's
# alone: a repository's own odw/ or json.py never runs in place of the engine.
PYTHONPATH="$here/core:$here/workspace" exec python3 -P -m odw.crates check .
