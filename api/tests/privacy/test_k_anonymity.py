"""Minimum group size policy and refusal response."""

from __future__ import annotations

import json

import pytest

from app.core.errors import PrivacyRefusalError
from app.privacy import k_anonymity


@pytest.mark.parametrize(
    ("count", "threshold", "expected"),
    [
        (0, 10, False),
        (9, 10, False),
        (10, 10, True),
        (11, 10, True),
        (0, 1, False),
        (1, 1, True),
    ],
)
def test_is_count_allowed(count: int, threshold: int, expected: bool) -> None:
    assert k_anonymity.is_count_allowed(count, threshold) is expected


def test_enforce_min_group_allows_large_or_empty_cells() -> None:
    k_anonymity.enforce_min_group([], 10)
    k_anonymity.enforce_min_group([10], 10)
    k_anonymity.enforce_min_group([10, 12, 100], 10)


@pytest.mark.parametrize("counts", [[9], [0], [10, 9], [11, 10, 2]])
def test_enforce_min_group_refuses_whole_query_if_any_small(counts: list[int]) -> None:
    with pytest.raises(PrivacyRefusalError) as caught:
        k_anonymity.enforce_min_group(counts, 10)

    exc = caught.value
    assert exc.status_code == 403
    assert exc.cause == "k_anonymity"
    assert exc.detail == "count below minimum group size"
    assert "9" not in exc.detail
    assert "10" not in exc.detail


def test_refusal_body_has_exact_fields_and_no_numbers() -> None:
    body = k_anonymity.refusal_body(10)
    assert body == {
        "error": "privacy_refusal",
        "reason": "count below minimum group size",
    }
    assert "count" not in body
    assert "10" not in json.dumps(body)


@pytest.mark.parametrize("bad", [0, -1, True, False, "10"])
def test_invalid_threshold_refused(bad: object) -> None:
    with pytest.raises(ValueError):
        k_anonymity.is_count_allowed(10, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        k_anonymity.enforce_min_group([], bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        k_anonymity.refusal_body(bad)  # type: ignore[arg-type]
