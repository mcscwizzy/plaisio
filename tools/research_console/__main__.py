"""Allow ``python -m tools.research_console`` to start the local server."""

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
