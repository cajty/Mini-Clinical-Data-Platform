"""Drug-name normalization and metformin token detection."""

from __future__ import annotations

import pytest

from app.normalization import drugs


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Metformin   HCl\t500   MG \n", "metformin hcl 500 mg"),
        ("ALREADY    normal", "already normal"),
        ("", ""),
        (" \t\n ", ""),
    ],
)
def test_normalize_drug_name(raw: str, expected: str) -> None:
    assert drugs.normalize_drug_name(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "metformin",
        "  Metformin HCl 500 MG ",
        "metformin er",
        "metformin-extended release",
        "glucophage metformin",
        "METFORMIN 500 MG ORAL TABLET",
    ],
)
def test_is_metformin_matches_token(raw: str) -> None:
    assert drugs.is_metformin(raw) is True


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "metforminx",
        "nonmetformin",
        "metformin2",
        "metfor min",
        "insulin glargine",
        "dimethylbiguanide",
    ],
)
def test_is_metformin_rejects_non_token(raw: str) -> None:
    assert drugs.is_metformin(raw) is False
