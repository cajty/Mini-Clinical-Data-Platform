"""Stream source CSVs with explicit headers and 1-based data-row numbers."""

from __future__ import annotations

import csv
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from app.core.errors import ValidationError

# Marker key added to row dicts whose cell count differs from the checked header.
MALFORMED_ROW_KEY = "__malformed_row__"


def csv_path(data_dir: Path, filename: str) -> Path:
    """Locate one source CSV under ``data_dir`` or raise ValidationError."""
    path = Path(data_dir) / filename
    if not path.is_file():
        raise ValidationError(f"missing source file: {filename}")
    return path


def _clean_header(raw_header: Sequence[str] | None) -> list[str]:
    if raw_header is None:
        raise ValidationError("empty CSV header")
    header = [column.strip() for column in raw_header]
    if not header or not any(header):
        raise ValidationError("empty CSV header")
    return header


@contextmanager
def _open_reader(path: Path) -> Iterator[csv.reader]:
    file_path = Path(path)
    if not file_path.is_file():
        raise ValidationError(f"source file not found: {file_path.name}")
    try:
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            yield csv.reader(handle)
    except csv.Error as exc:
        raise ValidationError("CSV could not be parsed") from exc
    except (OSError, UnicodeError) as exc:
        raise ValidationError("CSV could not be read") from exc


def check_columns(path: Path, required: Sequence[str]) -> None:
    """Verify the CSV header contains every required column; extra columns are allowed."""
    with _open_reader(path) as reader:
        header = _clean_header(next(reader, None))
    missing = [column for column in required if column not in header]
    if missing:
        raise ValidationError("missing required columns: " + ", ".join(missing))


def iter_csv_rows(path: Path) -> Iterator[tuple[int, dict[str, str]]]:
    """Yield (1-based data row number, string row dict); header is not counted.

    Missing cells become ``""``. Rows whose cell count differs from the header
    carry the ``MALFORMED_ROW_KEY`` marker so ingestion can log a malformed_row
    issue and continue.
    """
    with _open_reader(path) as reader:
        header = _clean_header(next(reader, None))
        expected = len(header)
        for row_number, cells in enumerate(reader, start=1):
            malformed = len(cells) != expected
            row = {
                column: (cells[index] if index < len(cells) else "")
                for index, column in enumerate(header)
            }
            if malformed:
                row[MALFORMED_ROW_KEY] = "1"
            yield row_number, row
