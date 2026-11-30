"""Fail a CI step when a JUnit report shows that no test actually ran.

Deselected tests never appear in the report. Skipped tests are parsed and then
excluded from the executed count. A missing or unreadable report is a failure.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


class JUnitReportError(Exception):
    """The JUnit file is missing, malformed, or internally inconsistent."""


@dataclass(frozen=True)
class JUnitSummary:
    total: int
    passed: int
    failed: int
    skipped: int
    executed: int


def _non_negative(element: ET.Element, name: str) -> int | None:
    raw = element.get(name)
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise JUnitReportError(f"JUnit attribute {name} is not an integer.") from exc
    if value < 0:
        raise JUnitReportError(f"JUnit attribute {name} is negative.")
    return value


def _suite_counts(suite: ET.Element) -> tuple[int, int, int, int]:
    cases = [child for child in list(suite) if child.tag == "testcase"]
    skipped_cases = 0
    failed_cases = 0
    for case in cases:
        tags = {child.tag for child in list(case)}
        if "skipped" in tags:
            skipped_cases += 1
        elif "failure" in tags or "error" in tags:
            failed_cases += 1

    total = _non_negative(suite, "tests")
    failures = _non_negative(suite, "failures")
    errors = _non_negative(suite, "errors")
    skipped = _non_negative(suite, "skipped")
    if cases:
        if total is None:
            total = len(cases)
        elif total != len(cases):
            raise JUnitReportError("JUnit tests attribute does not match testcase count.")
        if skipped is None:
            skipped = skipped_cases
        elif skipped != skipped_cases:
            raise JUnitReportError("JUnit skipped attribute does not match skipped testcases.")
        observed_failed = failed_cases
        reported_failed = (failures or 0) + (errors or 0)
        if failures is None and errors is None:
            failures = observed_failed
            errors = 0
        elif reported_failed != observed_failed:
            raise JUnitReportError("JUnit failure attributes do not match failed testcases.")
    else:
        total = 0 if total is None else total
        failures = 0 if failures is None else failures
        errors = 0 if errors is None else errors
        skipped = 0 if skipped is None else skipped

    failed = (failures or 0) + (errors or 0)
    if skipped > total or failed > total or skipped + failed > total:
        raise JUnitReportError("JUnit counts are inconsistent.")
    return total, failed, skipped, total - skipped


def summarize_junit(path: Path) -> JUnitSummary:
    if not path.is_file():
        raise JUnitReportError(f"JUnit report is missing: {path}")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise JUnitReportError(f"JUnit report is malformed: {path}") from exc

    if root.tag == "testsuites":
        suites = [child for child in list(root) if child.tag == "testsuite"]
        if not suites:
            suites = [root]
    elif root.tag == "testsuite":
        suites = [root]
    else:
        raise JUnitReportError(f"JUnit root {root.tag!r} is not a test suite.")

    total = failed = skipped = executed = 0
    for suite in suites:
        suite_total, suite_failed, suite_skipped, suite_executed = _suite_counts(suite)
        total += suite_total
        failed += suite_failed
        skipped += suite_skipped
        executed += suite_executed
    passed = total - failed - skipped
    return JUnitSummary(
        total=total,
        passed=passed,
        failed=failed,
        skipped=skipped,
        executed=executed,
    )


def exit_code(summary: JUnitSummary, pytest_status: int = 0) -> int:
    """Return pytest's status when tests ran, and fail a green all-skipped run."""
    if summary.executed == 0:
        return 1
    if summary.failed > 0 and pytest_status == 0:
        return 1
    if pytest_status != 0:
        return pytest_status
    return 0


def format_summary(summary: JUnitSummary) -> str:
    return (
        "JUnit summary: "
        f"total={summary.total} "
        f"passed={summary.passed} "
        f"failed={summary.failed} "
        f"skipped={summary.skipped} "
        f"executed={summary.executed}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--pytest-status", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        summary = summarize_junit(args.report)
    except JUnitReportError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(format_summary(summary))
    code = exit_code(summary, args.pytest_status)
    if summary.executed == 0:
        print("No tests executed. A skipped suite is not a pass.", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
