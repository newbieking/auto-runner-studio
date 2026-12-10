"""Command-line entry point for the generic automation runner."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from studio.plugin import load_plugin
from studio.runtime import AutoRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generic screen-recognition automation runner")
    parser.add_argument("--config", type=Path, required=True, help="Node contract JSON (v5, v4, v3, or legacy)")
    parser.add_argument("--templates", type=Path, required=True, help="Template image directory")
    parser.add_argument("--plugin", help="Game plugin module path or .py file exposing PLUGIN")
    parser.add_argument("--dry-run", type=Path, help="Run offline against a PNG file or directory")
    parser.add_argument("--live", action="store_true", help="Run live against Chrome CDP")
    parser.add_argument("--port", type=int, default=9222, help="Chrome CDP port (default: 9222)")
    parser.add_argument(
        "--url-contains",
        help="Select the only Chrome tab whose URL contains this value (case-insensitive)",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=50,
        help="Max loop iterations in live mode (default: 50; 0: unlimited, safety stops still apply)",
    )
    parser.add_argument(
        "--debug-dir",
        type=Path,
        default=Path("captures/auto_runner_debug"),
    )
    parser.add_argument(
        "--shots",
        type=Path,
        help="Live mode: save a keyframe PNG on every state change",
    )
    args = parser.parse_args(argv)

    runner = AutoRunner(args.config, args.templates, plugin=load_plugin(args.plugin))
    if args.dry_run:
        return runner.run_dry(args.dry_run)
    if args.live:
        return runner.run_live(
            port=args.port,
            url_contains=args.url_contains,
            max_steps=args.max_steps,
            debug_dir=args.debug_dir,
            shot_dir=args.shots,
        )

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
