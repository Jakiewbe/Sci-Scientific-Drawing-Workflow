"""Module entrypoint for `python -m sci_fig.mcp`."""
from __future__ import annotations

from sci_fig.mcp.server import main

if __name__ == "__main__":
    raise SystemExit(main())
