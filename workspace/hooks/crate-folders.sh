#!/bin/sh
# crate-folders (pre-commit, RFC 0022): every tracked Rust crate's folder is its name below its Cargo workspace's
# crate-prefix. The engine is odw crates' (workspace/odw/crates.py in this checkout), so a repository needs no odw on
# its PATH; Python 3.11 or later (tomllib).
here="$(cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")/../.." && pwd)"
PYTHONPATH="$here/core:$here/workspace${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m odw.crates check .
