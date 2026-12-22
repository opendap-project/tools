"""Run odw component's engine, component/validate.py: run by bin/odw-component in the tools root's
environment with its engines group (pyproject.toml, uv.lock at the root)."""
import sys

from validate import main

sys.exit(main(sys.argv[1:]))
