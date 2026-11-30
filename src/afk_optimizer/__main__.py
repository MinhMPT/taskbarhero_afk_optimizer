"""Package entrypoint: `python -m afk_optimizer` launches the desktop GUI."""

from __future__ import annotations

import sys

from .ui import main

if __name__ == "__main__":
    sys.exit(main())
