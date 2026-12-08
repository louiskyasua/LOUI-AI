"""Desktop application entry point: python -m app.main."""

from __future__ import annotations

import sys

from app.runtime import create_runtime
from app.ui.chat_window import run_desktop


def main() -> int:
    runtime = create_runtime()
    return run_desktop(runtime)


if __name__ == "__main__":
    sys.exit(main())
