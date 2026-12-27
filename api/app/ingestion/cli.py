"""Command-line entrypoint for the ingest pipeline."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from app.config import Settings
from app.core.errors import AppError
from app.ingestion.pipeline import run_pipeline
from app.ingestion.report import format_ingest_report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ingestion.cli",
        description="Rebuild the pseudonymized Mini Clinical Data Platform DuckDB file.",
    )
    parser.add_argument("--data", required=True, type=Path, help="folder with the four source CSVs")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="target DuckDB path (default: MCDP_DB_PATH)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="explicitly allow replacing an existing target database",
    )
    parser.add_argument(
        "--shift-dates",
        action="store_true",
        help="apply a deterministic bounded per-patient date shift (bonus)",
    )
    return parser


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    raw_args = list(argv) if argv is not None else None
    return _parser().parse_args(raw_args)


def _execute(args: argparse.Namespace) -> tuple[int, str]:
    try:
        settings = Settings.from_env()
        db_path = args.db_path if args.db_path is not None else settings.db_path
        report = run_pipeline(
            args.data,
            db_path,
            settings.hmac_key,
            reset=args.reset,
            shift_dates=args.shift_dates,
        )
    except AppError as exc:
        return 1, f"pipeline failed: {exc.detail}"
    except (OSError, ValueError):
        return 1, "pipeline failed: invalid configuration or input"
    except Exception:
        return 1, "pipeline failed: unexpected error"
    return 0, format_ingest_report(report)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI args, run the pipeline, print safe report; return exit code."""
    code, message = _execute(_parse_args(argv))
    stream = sys.stdout if code == 0 else sys.stderr
    print(message, file=stream)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
