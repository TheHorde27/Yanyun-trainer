"""CLI entry point for `python -m yanyun_optimizer.cli`."""

from __future__ import annotations

import sys

from yanyun_optimizer.cli.app import main

if __name__ == "__main__":
    sys.exit(main())
