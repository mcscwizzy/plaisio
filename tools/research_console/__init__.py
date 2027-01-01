"""Private, local-only PLAISIO Research Console.

This package is intentionally excluded from public runtime and deployment
packages. Import it only from local operator commands or private tests.
"""

__all__ = ["create_app"]

from .app import create_app
