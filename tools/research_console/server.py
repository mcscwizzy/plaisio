"""Local server entry point for the private PLAISIO Research Console.

Run from the repository root:

    .venv/bin/python -m tools.research_console.server --demo

The server binds to 127.0.0.1:8790 by default and refuses non-loopback bind
addresses unless --allow-non-loopback is passed explicitly. This is a private
local tool; it is never mounted in the public PLAISIO web app.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .app import create_app
from .config import (
    ConsoleConfig,
    ConsoleConfigError,
    DEFAULT_HOST,
    DEFAULT_PORT,
)
from .demo import build_demo_workspace


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.research_console.server",
        description="Private local-only PLAISIO Research Console (bind 127.0.0.1:8790 by default).",
    )
    parser.add_argument("--demo", action="store_true", help="Use the isolated, clearly marked synthetic demonstration workspace.")
    parser.add_argument("--rebuild-demo", action="store_true", help="Rebuild the isolated synthetic demonstration workspace from bundled synthetic fixtures.")
    parser.add_argument("--state-dir", default=None, help="Private isolated state root (default: ignored .bhf-data/podcast-research).")
    parser.add_argument("--registry", default=None, help="Private draft registry path (never the tracked source registry).")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Loopback bind host (default: {DEFAULT_HOST}).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default: {DEFAULT_PORT}).")
    parser.add_argument("--allow-non-loopback", action="store_true", help="Explicitly allow binding a non-loopback address. Not recommended.")
    parser.add_argument("--operator-token", default=None, help="Operator token (default: env or private token file).")
    parser.add_argument("--reviewer-token", default=None, help="Reviewer token (default: env or private token file).")
    parser.add_argument("--git-repo-root", default=None, help="Isolated Git repository root for the authorized publication workflow (default: current repository).")
    parser.add_argument("--git-binary", default=None, help="Local git executable (default: git or env).")
    parser.add_argument("--gh-binary", default=None, help="Local GitHub CLI executable (default: gh or env).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = ConsoleConfig.build(
            root=Path.cwd(),
            state_dir=args.state_dir,
            registry_path=args.registry,
            host=args.host,
            port=args.port,
            operator_token=args.operator_token,
            reviewer_token=args.reviewer_token,
            demo=bool(args.demo or args.rebuild_demo),
            allow_non_loopback=bool(args.allow_non_loopback),
            git_repo_root=args.git_repo_root,
            git_binary=args.git_binary,
            gh_binary=args.gh_binary,
        )
    except ConsoleConfigError as exc:
        print(f"Research Console configuration error: {exc.code}: {exc.message}", file=sys.stderr)
        return 2

    if args.demo or args.rebuild_demo:
        try:
            summary = build_demo_workspace(config, rebuild=bool(args.rebuild_demo))
        except ConsoleConfigError as exc:
            print(f"Research Console demo error: {exc.code}: {exc.message}", file=sys.stderr)
            return 2
        print("Synthetic demo workspace (isolated; no real research or scholarly approval):")
        print(f"  state_dir={summary['state_dir']}")
        print(f"  sources={summary['source_count']} episodes={summary['episode_count']} jobs={summary['job_count']}")
        print(f"  job_status_counts={summary['job_status_counts']}")
        print(f"  active_sessions={summary['active_session_count']} observations={summary['observation_count']}")
        print(f"  demo_marker={summary['marker']}")

    app = create_app(config)
    bind_host = config.host
    display_host = "127.0.0.1" if bind_host in {"localhost", "::1"} else bind_host
    scheme = "http"
    url = f"{scheme}://{display_host}:{config.port}/"
    print()
    print("PLAISIO Research Console — private, local-only")
    print(f"URL: {url}")
    print(f"Bind: {bind_host}:{config.port} (loopback only unless explicitly allowed)")
    print(f"State root: {config.state_dir}")
    print(f"Private draft registry: {config.registry_path}")
    print(f"Demo workspace: {'yes (isolated synthetic)' if config.is_demo_workspace else 'no'}")
    print("Local session tokens (keep private; never share or commit):")
    print(f"  operator (worker/queue/settings/prompts): {config.operator_token}")
    print(f"  reviewer (editorial/rights/publication): {config.reviewer_token}")
    print("Open the URL in a local browser and sign in with one token.")
    print("Access logging is disabled so local tokens and private research paths are not written to logs.")
    print()

    import uvicorn

    # Keep request/access logs disabled: query strings and paths may contain
    # private console state, and session tokens must never be logged.
    uvicorn.run(app, host=bind_host, port=config.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
