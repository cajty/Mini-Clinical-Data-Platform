"""CSV reader: headers, row numbers, malformed rows, safe errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.errors import ValidationError
from app.ingestion import reader


def test_csv_path_returns_existing_and_refuses_missing(tmp_path: Path) -> None:
    path = tmp_path / "patients.csv"
    path.write_text("Id,BIRTHDATE\nP1,1980-01-01\n", encoding="utf-8")

    assert reader.csv_path(tmp_path, "patients.csv") == path
    with pytest.raises(ValidationError) as caught:
        reader.csv_path(tmp_path, "missing.csv")
    assert "missing.csv" in caught.value.detail
    assert str(tmp_path) not in caught.value.detail


def test_check_columns_accepts_extra_and_bom(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("\ufeffA,B,EXTRA\n1,2,3\n", encoding="utf-8")

    reader.check_columns(path, ["A", "B"])


def test_check_columns_names_missing_columns_without_values(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("A,SECRET\nrow-secret-value,2\n", encoding="utf-8")

    with pytest.raises(ValidationError) as caught:
        reader.check_columns(path, ["A", "B", "C"])

    assert "B" in caught.value.detail
    assert "C" in caught.value.detail
    assert "row-secret-value" not in caught.value.detail


def test_check_columns_empty_or_missing_file(tmp_path: Path) -> None:
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValidationError):
        reader.check_columns(empty, ["A"])
    with pytest.raises(ValidationError):
        reader.check_columns(tmp_path / "missing.csv", ["A"])


def test_iter_csv_rows_numbers_data_rows_and_marks_malformed(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text(
        "A,B,C\n"
        "x,y,z\n"
        "1,2\n"
        "3,4,5,6\n",
        encoding="utf-8",
    )

    rows = list(reader.iter_csv_rows(path))

    assert [number for number, _row in rows] == [1, 2, 3]
    assert rows[0][1] == {"A": "x", "B": "y", "C": "z"}
    assert rows[1][1]["A"] == "1"
    assert rows[1][1]["B"] == "2"
    assert rows[1][1]["C"] == ""
    assert reader.MALFORMED_ROW_KEY in rows[1][1]
    assert rows[2][1]["C"] == "5"
    assert "6" not in rows[2][1].values()
    assert reader.MALFORMED_ROW_KEY in rows[2][1]


def test_iter_csv_rows_header_only_yields_nothing(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("A,B\n", encoding="utf-8")
    assert list(reader.iter_csv_rows(path)) == []


def test_iter_csv_rows_empty_header_or_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("\nA\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        list(reader.iter_csv_rows(path))
    with pytest.raises(ValidationError):
        list(reader.iter_csv_rows(tmp_path / "missing.csv"))
