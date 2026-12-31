"""Run odw sim's engine (cli.py, over runner.py and study.py): `python3 sim/__main__.py ARGS...`, as bin/odw-sim does."""
import sys

from cli import main

sys.exit(main(sys.argv[1:]))
