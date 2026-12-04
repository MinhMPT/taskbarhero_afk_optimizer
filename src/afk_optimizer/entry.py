"""Frozen-executable entrypoint for PyInstaller builds."""

from __future__ import annotations

import sys

from afk_optimizer.ui import main

if __name__ == "__main__":
    sys.exit(main())
