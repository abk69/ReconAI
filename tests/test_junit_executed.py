"""The PostgreSQL CI gate must fail when JUnit shows no executed tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.junit_executed import (
    JUnitReportError,
    exit_code,
    summarize_junit,
)


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def test_executed_count_excludes_skips_and_ignores_tests_not_in_the_report(tmp_path: Path) -> None:
    report = _write(
        tmp_path / "junit.xml",
        """<?xml version="1.0" ?>
<testsuites>
  <testsuite name="pytest" tests="3" failures="1" errors="0" skipped="1">
    <testcase classname="tests.test_postgres_jobs" name="ran" />
    <testcase classname="tests.test_postgres_jobs" name="broke">
      <failure message="boom" />
    </testcase>
    <testcase classname="tests.test_postgres_jobs" name="later">
      <skipped message="not this database" />
    </testcase>
  </testsuite>
</testsuites>
""",
    )
    summary = summarize_junit(report)
    assert summary.total == 3
    assert summary.passed == 1
    assert summary.failed == 1
    assert summary.skipped == 1
    assert summary.executed == 2
    assert exit_code(summary, pytest_status=1) == 1
    assert exit_code(summary, pytest_status=0) == 1


def test_all_skipped_report_fails_even_when_pytest_exits_zero(tmp_path: Path) -> None:
    report = _write(
        tmp_path / "junit.xml",
        """<?xml version="1.0" ?>
<testsuite name="pytest" tests="2" failures="0" errors="0" skipped="2">
  <testcase classname="tests.test_postgres_jobs" name="one"><skipped /></testcase>
  <testcase classname="tests.test_postgres_jobs" name="two"><skipped /></testcase>
</testsuite>
""",
    )
    summary = summarize_junit(report)
    assert summary.executed == 0
    assert summary.passed == 0
    assert exit_code(summary, pytest_status=0) == 1


def test_passing_report_stays_green(tmp_path: Path) -> None:
    report = _write(
        tmp_path / "junit.xml",
        """<?xml version="1.0" ?>
<testsuites tests="1">
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="tests.test_postgres_profile" name="head" />
  </testsuite>
</testsuites>
""",
    )
    summary = summarize_junit(report)
    assert summary.executed == 1
    assert summary.passed == 1
    assert exit_code(summary, pytest_status=0) == 0


def test_missing_and_malformed_reports_are_not_success(tmp_path: Path) -> None:
    with pytest.raises(JUnitReportError, match="missing"):
        summarize_junit(tmp_path / "absent.xml")
    broken = _write(tmp_path / "broken.xml", "<testsuites><testsuite>")
    with pytest.raises(JUnitReportError, match="malformed"):
        summarize_junit(broken)
    mismatch = _write(
        tmp_path / "mismatch.xml",
        """<testsuite tests="2" skipped="0"><testcase name="only" /></testsuite>""",
    )
    with pytest.raises(JUnitReportError, match="does not match"):
        summarize_junit(mismatch)
