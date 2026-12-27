"""Summarize and format ingest counts (rule names and counts only, no raw rows)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.normalization.registry import rule_codes, rule_descriptions


def count_by_rule(issues: Sequence[Mapping[str, object]]) -> dict[str, int]:
    """Aggregate issue counts per rule from structured issue records."""
    counts: dict[str, int] = {}
    for issue in issues:
        rule = str(issue.get("rule", ""))
        counts[rule] = counts.get(rule, 0) + 1
    return counts


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _count(values: Mapping[str, object], key: str) -> int:
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _format_file_line(name: str, stats: object) -> str:
    data = _mapping(stats)
    return (
        f"  {name}: read={_count(data, 'read')} accepted={_count(data, 'accepted')} "
        f"rejected={_count(data, 'rejected')} removed={_count(data, 'removed')}"
    )


def _format_rule_lines(rule_counts: Mapping[str, object]) -> list[str]:
    descriptions = rule_descriptions()
    return [
        f"  {rule}: {_count(rule_counts, rule)} — {descriptions[rule]}"
        for rule in rule_codes()
    ]


def format_ingest_report(report: Mapping[str, object]) -> str:
    """Format a CLI report using only filenames, rule names/descriptions, and counts."""
    totals = _mapping(report.get("totals"))
    files = _mapping(report.get("files"))
    rules = _mapping(report.get("rule_counts"))
    lines = ["Mini Clinical Data Platform — ingest report"]
    source_files = report.get("source_files")
    if isinstance(source_files, list):
        lines.append("Source files: " + ", ".join(str(name) for name in source_files))
    lines.append(
        f"Totals: read={_count(totals, 'read')} accepted={_count(totals, 'accepted')} "
        f"rejected={_count(totals, 'rejected')} removed={_count(totals, 'removed')}"
    )
    lines.append("Per file:")
    lines.extend(_format_file_line(name, stats) for name, stats in files.items())
    lines.append("Rules:")
    lines.extend(_format_rule_lines(rules))
    return "\n".join(lines)
