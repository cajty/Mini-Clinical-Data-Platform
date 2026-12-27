"""CLI exit codes/safe errors and report formatting."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import connect_read_only
from app.ingestion import cli, report
from app.ingestion.pipeline import run_pipeline
from app.privacy import pseudonym
from app.privacy.date_shift import date_offset

KEY = "test-ingestion-key"


def _count(db_path: Path) -> int:
    conn = connect_read_only(db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0])
    finally:
        conn.close()


def test_format_ingest_report_contains_only_counts(
    bad_dir: Path, tmp_path: Path
) -> None:
    db_path = tmp_path / "format.duckdb"
    pipeline_report = run_pipeline(bad_dir, db_path, KEY, reset=True)

    text = report.format_ingest_report(pipeline_report)

    assert "Totals: read=33 accepted=9 rejected=20 removed=4" in text
    assert "observations.csv: read=13 accepted=3 rejected=9 removed=1" in text
    assert "unit_mismatch: 3" in text
    assert "duplicate_row: 4" in text
    assert "RAW-PAT-" not in text
    assert "RAW-ENC-" not in text
    assert "555-00-0001" not in text


def test_cli_success_prints_report(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", KEY)
    db_path = tmp_path / "cli.duckdb"

    code = cli.main(["--data", str(valid_dir), "--db-path", str(db_path), "--reset"])
    captured = capsys.readouterr()

    assert code == 0
    assert "Totals: read=16 accepted=16 rejected=0 removed=0" in captured.out
    assert "RAW-PAT-" not in captured.out
    assert captured.err == ""
    assert _count(db_path) == 4


def test_cli_requires_reset_to_replace_existing(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", KEY)
    db_path = tmp_path / "cli-rebuild.duckdb"
    args = ["--data", str(valid_dir), "--db-path", str(db_path)]

    assert cli.main([*args, "--reset"]) == 0
    capsys.readouterr()
    assert cli.main(args) == 1
    assert "already exists" in capsys.readouterr().err
    assert cli.main([*args, "--reset"]) == 0
    assert "Totals: read=16" in capsys.readouterr().out


def test_cli_missing_hmac_key_is_safe(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", "")
    db_path = tmp_path / "no-key.duckdb"

    code = cli.main(["--data", str(valid_dir), "--db-path", str(db_path), "--reset"])
    captured = capsys.readouterr()

    assert code == 1
    assert "hmac key is required" in captured.err
    assert "Traceback" not in captured.err
    assert not db_path.exists()


def test_cli_missing_data_is_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", KEY)
    db_path = tmp_path / "missing-data.duckdb"

    code = cli.main(["--data", str(tmp_path / "missing"), "--db-path", str(db_path), "--reset"])
    captured = capsys.readouterr()

    assert code == 1
    assert "missing source file" in captured.err
    assert "Traceback" not in captured.err
    assert not db_path.exists()


def test_cli_unexpected_error_does_not_echo_raw_text(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", KEY)

    def explode(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("RAW-PAT-001")

    monkeypatch.setattr(cli, "run_pipeline", explode)
    code = cli.main(["--data", str(valid_dir), "--db-path", str(tmp_path / "x.duckdb"), "--reset"])
    captured = capsys.readouterr()

    assert code == 1
    assert captured.err == "pipeline failed: unexpected error\n"
    assert "RAW-PAT-001" not in captured.err
    assert "RAW-PAT-001" not in captured.out


def test_cli_shift_dates_flag_rewrites_dates(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import date, timedelta

    monkeypatch.setenv("MCDP_HMAC_KEY", KEY)
    db_path = tmp_path / "shifted.duckdb"
    code = cli.main(
        ["--data", str(valid_dir), "--db-path", str(db_path), "--reset", "--shift-dates"]
    )
    capsys.readouterr()
    assert code == 0

    p1 = pseudonym.patient_pseudo(KEY, "RAW-PAT-001")
    conn = connect_read_only(db_path)
    try:
        birth = conn.execute(
            "SELECT birth_date FROM patients WHERE patient_pseudo = ?", [p1]
        ).fetchone()[0]
    finally:
        conn.close()
    assert birth == date(1980, 1, 1) + timedelta(days=date_offset(p1))
