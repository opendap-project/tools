"""Run odw mech's engine (cli.py): `python3 mechanical/interfere/__main__.py ARGS...`, as bin/odw-mech does."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cli import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
