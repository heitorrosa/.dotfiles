#!/usr/bin/env python3
"""CLI entry point for the Qtile acceptance check suite (see check_suite.cli)."""
import sys

from check_suite.cli import main

if __name__ == "__main__":
    sys.exit(main())
