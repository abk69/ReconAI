"""Failure diagnostics must not retain fixture credentials."""

from __future__ import annotations

import zipfile
from pathlib import Path

from scripts.browser_e2e import _redact_zip, redact_diagnostics


def test_redact_diagnostics_removes_passwords_cookies_and_keys() -> None:
    raw = "\n".join(
        [
            "password=correct-horse-battery",
            "login another-strong-pass",
            "GEMINI_API_KEY=live-secret",
            "DATABASE_URL=postgresql+psycopg://reconai:reconai@localhost:5432/reconai",
            'Cookie: reconai_session=abc',
            '{"set-cookie": "reconai_csrf=def"}',
            "Authorization: Bearer token-value",
        ]
    )
    cleaned = redact_diagnostics(raw)
    assert "correct-horse-battery" not in cleaned
    assert "another-strong-pass" not in cleaned
    assert "live-secret" not in cleaned
    assert "reconai:reconai" not in cleaned
    assert "reconai_session=abc" not in cleaned
    assert "reconai_csrf=def" not in cleaned
    assert "token-value" not in cleaned
    assert "[redacted]" in cleaned


def test_trace_zip_redacts_network_text_and_keeps_screenshots(tmp_path: Path) -> None:
    archive = tmp_path / "trace.zip"
    network = '{"cookie": "reconai_session=abc", "post": "correct-horse-battery"}'
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("0.network", network)
        handle.writestr("screenshot.png", b"\x89PNG-bytes")
    _redact_zip(archive)
    with zipfile.ZipFile(archive) as handle:
        network = handle.read("0.network").decode("utf-8")
        screenshot = handle.read("screenshot.png")
    assert "correct-horse-battery" not in network
    assert "reconai_session=abc" not in network
    assert screenshot == b"\x89PNG-bytes"
