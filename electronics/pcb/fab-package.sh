#!/bin/sh
# Build a fab + assembly package for one KiCad project, locally: fab-package.sh --help for the usage.
# The engine is fab.py, next to it (HL-125); this entry point stays for its callers (/opendap:fab-package).
exec "${ODAP_PYTHON:-${ODAPKIT_PYTHON3:-python3}}" -P "$(cd "$(dirname "$0")" && pwd)/fab.py" "$@"
