"""With REQUIRE_TEST_DB set (CI), a skipped test is a failed one: a database test that
silently did not run proves nothing."""

from __future__ import annotations

import os

import pytest


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if os.getenv("REQUIRE_TEST_DB") and report.skipped:
        report.outcome = "failed"
        report.longrepr = f"skipped while REQUIRE_TEST_DB is set: {report.longrepr}"
    return report
