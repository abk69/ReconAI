"""Isolated browser run for the small Playwright suite.

Starts a temporary SQLite API, a production Next.js server, and Playwright.
The worker starts only after the queued-job checks. Nothing here uses the
demo database, demo storage, or a live Gemini key. A failed run keeps redacted
logs, traces, and screenshots under ``.artifacts/browser-e2e``.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
ARTIFACTS = ROOT / ".artifacts" / "browser-e2e"
ADMIN_EMAIL = "admin@example.com"
VIEWER_EMAIL = "viewer@example.com"
ADMIN_PASSWORD = "correct-horse-battery"
VIEWER_PASSWORD = "another-strong-pass"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait(url: str, timeout: float = 90) -> None:
    deadline = time.time() + timeout
    last_error = "no response"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
                last_error = f"HTTP {response.status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
        time.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for {url}: {last_error}")


def _stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=8)


def _tail(path: Path) -> str:
    if not path.exists():
        return ""
    lines = redact_diagnostics(path.read_text(encoding="utf-8", errors="replace")).splitlines()
    return "\n".join(lines[-80:])


def redact_diagnostics(text: str) -> str:
    """Remove fixture passwords, cookie values, and credential-shaped lines."""
    text = text.replace(ADMIN_PASSWORD, "[redacted]")
    text = text.replace(VIEWER_PASSWORD, "[redacted]")
    text = re.sub(r"(?i)(GEMINI_API_KEY\s*[=:]\s*)\S+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(DATABASE_URL\s*[=:]\s*)\S+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(password[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(\"set-cookie\"\s*:\s*\")[^\"]*", r"\1[redacted]", text)
    text = re.sub(r"(?i)(\"cookie\"\s*:\s*\")[^\"]*", r"\1[redacted]", text)
    text = re.sub(r"(?i)(set-cookie\s*:\s*)[^\r\n]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(cookie\s*:\s*)[^\r\n]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(authorization\s*:\s*)[^\r\n]+", r"\1[redacted]", text)
    return text


def _redact_zip(path: Path) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            name = info.filename.lower()
            if name.endswith((".network", ".har", ".log", ".json", ".txt", ".trace")):
                with contextlib.suppress(UnicodeDecodeError):
                    data = redact_diagnostics(data.decode("utf-8")).encode("utf-8")
            target.writestr(info, data)
    temporary.replace(path)


def _redact_tree(root: Path) -> None:
    if not root.exists():
        return
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".zip":
            try:
                _redact_zip(path)
            except (OSError, zipfile.BadZipFile):
                path.unlink(missing_ok=True)
            continue
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".webm"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        path.write_text(redact_diagnostics(text), encoding="utf-8")


def _copy_log(source: Path, destination: Path) -> None:
    if not source.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        redact_diagnostics(source.read_text(encoding="utf-8", errors="replace")),
        encoding="utf-8",
    )


def _preserve_diagnostics(api_log: Path, web_log: Path, worker_log: Path) -> None:
    """Keep failure evidence outside the temporary directory, without the database."""
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    logs = ARTIFACTS / "logs"
    _copy_log(api_log, logs / "api.log")
    _copy_log(web_log, logs / "web.log")
    _copy_log(worker_log, logs / "worker.log")
    playwright_output = FRONTEND / "test-results"
    if playwright_output.exists():
        shutil.copytree(playwright_output, ARTIFACTS / "playwright", dirs_exist_ok=True)
    _redact_tree(ARTIFACTS)


def _clean_success_output() -> None:
    shutil.rmtree(ARTIFACTS, ignore_errors=True)
    shutil.rmtree(FRONTEND / "test-results", ignore_errors=True)
    shutil.rmtree(FRONTEND / "playwright-report", ignore_errors=True)


def _env(database: Path, storage: Path, api_port: int, web_port: int) -> dict[str, str]:
    env = os.environ.copy()
    browsers = env.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if browsers and not Path(browsers).exists():
        env.pop("PLAYWRIGHT_BROWSERS_PATH", None)
    env["APP_ENV"] = "local"
    env["DATABASE_URL"] = f"sqlite:///{database.as_posix()}"
    env["STORAGE_ROOT"] = str(storage)
    env["GEMINI_API_KEY"] = ""
    env["CORS_ORIGINS"] = f"http://localhost:{web_port}"
    env["NEXT_PUBLIC_API_BASE_URL"] = f"http://localhost:{api_port}"
    env["E2E_WEB_URL"] = f"http://localhost:{web_port}"
    env["E2E_API_URL"] = f"http://localhost:{api_port}"
    env["E2E_ADMIN_EMAIL"] = ADMIN_EMAIL
    env["E2E_ADMIN_PASSWORD"] = ADMIN_PASSWORD
    env["E2E_VIEWER_EMAIL"] = VIEWER_EMAIL
    env["E2E_VIEWER_PASSWORD"] = VIEWER_PASSWORD
    return env


def _run(command: list[str], env: dict[str, str], cwd: Path) -> None:
    completed = subprocess.run(command, cwd=cwd, env=env, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"Command failed ({completed.returncode}): {' '.join(command)}")


def main() -> int:
    node = shutil.which("node")
    npx = shutil.which("npx.cmd") or shutil.which("npx")
    next_bin = FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next"
    if node is None or npx is None or not next_bin.exists():
        print("Node, npx, and frontend dependencies are required.", file=sys.stderr)
        return 1

    api_port = _free_port()
    web_port = _free_port()
    shutil.rmtree(ARTIFACTS, ignore_errors=True)
    ARTIFACTS.mkdir(parents=True)
    temp = tempfile.TemporaryDirectory(prefix="reconai-browser-")
    root = Path(temp.name)
    database = root / "browser.db"
    storage = root / "documents"
    storage.mkdir()
    pdf = root / "purchase-order.pdf"
    review_pdf = root / "purchase-order-review.pdf"
    api_log = root / "api.log"
    web_log = root / "web.log"
    worker_log = root / "worker.log"
    env = _env(database, storage, api_port, web_port)
    env["E2E_PDF"] = str(pdf)
    env["E2E_PDF_REVIEW"] = str(review_pdf)
    api: subprocess.Popen[bytes] | None = None
    web: subprocess.Popen[bytes] | None = None
    worker: subprocess.Popen[bytes] | None = None
    failed = False
    playwright_output = str(ARTIFACTS / "playwright")
    try:
        _run([sys.executable, "-m", "alembic", "upgrade", "head"], env, ROOT)
        _run(
            [
                sys.executable,
                "-c",
                (
                    "import os\n"
                    "from app.db.session import get_session_factory\n"
                    "from app.domain.enums import MembershipRole\n"
                    "from app.identity.service import AuthService\n"
                    "session = get_session_factory()()\n"
                    "tenant, _user = AuthService(session).bootstrap(\n"
                    "    email=os.environ['E2E_ADMIN_EMAIL'],\n"
                    "    password=os.environ['E2E_ADMIN_PASSWORD'],\n"
                    "    tenant_name='Browser tenant')\n"
                    "AuthService(session).provision_user(\n"
                    "    email=os.environ['E2E_VIEWER_EMAIL'],\n"
                    "    password=os.environ['E2E_VIEWER_PASSWORD'],\n"
                    "    role=MembershipRole.VIEWER, tenant_id=tenant.id)\n"
                    "session.close()\n"
                ),
            ],
            env,
            ROOT,
        )
        _run(
            [
                sys.executable,
                "-c",
                (
                    "import os\n"
                    "from pathlib import Path\n"
                    "from tests.test_validation_workflow import _make_pdf, _purchase_order\n"
                    "po = _purchase_order()\n"
                    "Path(os.environ['E2E_PDF']).write_bytes(_make_pdf(po))\n"
                    "Path(os.environ['E2E_PDF_REVIEW']).write_bytes(\n"
                    "    _make_pdf(po + '\\nWORKSPACE COPY\\n'))\n"
                ),
            ],
            env,
            ROOT,
        )
        with api_log.open("wb") as api_handle:
            api = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                ],
                cwd=ROOT,
                env=env,
                stdout=api_handle,
                stderr=subprocess.STDOUT,
            )
        _run([node, str(next_bin), "build"], env, FRONTEND)
        with web_log.open("wb") as web_handle:
            web = subprocess.Popen(
                [node, str(next_bin), "start", "--hostname", "localhost", "--port", str(web_port)],
                cwd=FRONTEND,
                env=env,
                stdout=web_handle,
                stderr=subprocess.STDOUT,
            )
        _wait(f"http://127.0.0.1:{api_port}/health")
        _wait(f"http://localhost:{web_port}/login")
        _run(
            [
                npx,
                "playwright",
                "test",
                "e2e/empty.spec.ts",
                "e2e/queued.spec.ts",
                "--output",
                playwright_output,
            ],
            env,
            FRONTEND,
        )
        with worker_log.open("wb") as worker_handle:
            worker = subprocess.Popen(
                [sys.executable, "-m", "app.workers"],
                cwd=ROOT,
                env=env,
                stdout=worker_handle,
                stderr=subprocess.STDOUT,
            )
        _wait(f"http://127.0.0.1:{api_port}/health/worker")
        _run(
            [npx, "playwright", "test", "e2e/workspace.spec.ts", "--output", playwright_output],
            env,
            FRONTEND,
        )
    except Exception as exc:
        failed = True
        print(redact_diagnostics(str(exc)), file=sys.stderr)
        print("--- api ---", file=sys.stderr)
        print(_tail(api_log), file=sys.stderr)
        print("--- web ---", file=sys.stderr)
        print(_tail(web_log), file=sys.stderr)
        print("--- worker ---", file=sys.stderr)
        print(_tail(worker_log), file=sys.stderr)
        return 1
    finally:
        _stop(worker)
        _stop(web)
        _stop(api)
        if failed:
            try:
                _preserve_diagnostics(api_log, web_log, worker_log)
            except Exception as preserve_exc:
                print(redact_diagnostics(str(preserve_exc)), file=sys.stderr)
        else:
            _clean_success_output()
        with contextlib.suppress(OSError):
            temp.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
