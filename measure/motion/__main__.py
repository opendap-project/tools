"""Run odw motion's engine, motion/cli.py: `python3 motion ARGS...`, as bin/odw-motion does."""
import sys

from cli import main

sys.exit(main(sys.argv[1:]))
