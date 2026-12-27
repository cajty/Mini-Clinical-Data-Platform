"""Deterministic bounded per-patient date-shift offsets."""

from __future__ import annotations

import pytest

from app.privacy import date_shift


def test_offset_is_deterministic_bounded_and_pseudonym_derived() -> None:
    offsets = [date_shift.date_offset(f"PAT-{index:012X}") for index in range(200)]
    assert all(-1825 <= offset <= 1825 for offset in offsets)
    assert len(set(offsets)) > 10
    assert date_shift.date_offset("PAT-AAAA") == date_shift.date_offset(" PAT-AAAA ")
    assert date_shift.date_offset("PAT-AAAA", max_shift_days=0) == 0
    small = [date_shift.date_offset(f"PAT-{index}", max_shift_days=5) for index in range(50)]
    assert all(-5 <= offset <= 5 for offset in small)


@pytest.mark.parametrize("pseudo", ["", "   ", None, 123])
def test_invalid_pseudonym_refused(pseudo: object) -> None:
    with pytest.raises(ValueError):
        date_shift.date_offset(pseudo)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_max", [-1, True, False, "5", 1.5])
def test_invalid_max_shift_refused(bad_max: object) -> None:
    with pytest.raises(ValueError):
        date_shift.date_offset("PAT-AAAA", bad_max)  # type: ignore[arg-type]
