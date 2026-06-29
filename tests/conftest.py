"""Pytest fixtures for e2e tests.

The container fixture starts Docker if no server is already running on :5000;
otherwise it reuses the existing running container to avoid double-start.
"""
import subprocess
import time
import urllib.request
import urllib.error

import pytest

BASE_URL = "http://localhost:5000"
CONTAINER = "esign-web"
IMAGE = "docker-esign-ubuntu"


def _is_running() -> bool:
    try:
        urllib.request.urlopen(f"{BASE_URL}/", timeout=2)
        return True
    except Exception:
        return False


def _wait_ready(timeout: int = 60) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _is_running():
            return True
        time.sleep(1)
    return False


@pytest.fixture(scope="session")
def container():
    """Yield the base URL.  Starts Docker only when nothing is already running."""
    already_running = _is_running()

    if not already_running:
        import subprocess, os
        project_root = "/home/tom/github/tom-sapletta-com/docker-esign"
        subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
        subprocess.check_call([
            "docker", "run", "-d",
            "--name", CONTAINER,
            "--privileged",
            "-v", f"{project_root}/pdfs/output:/pdfs/output",
            "-p", "5000:5000",
            "-e", "ENABLE_WEB=1",
            IMAGE,
        ])
        if not _wait_ready(60):
            subprocess.run(["docker", "logs", CONTAINER])
            pytest.fail("Container did not become ready within 60 s")

    yield BASE_URL

    if not already_running:
        subprocess.run(["docker", "stop", CONTAINER], capture_output=True)
        subprocess.run(["docker", "rm", CONTAINER], capture_output=True)


@pytest.fixture(scope="session")
def minimal_pdf() -> bytes:
    """Minimal valid PDF-1.4 document (one page, one text element)."""
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
        b"/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length 44>>stream\n"
        b"BT /F1 18 Tf 100 700 Td (Test PDF) Tj ET\n"
        b"endstream\nendobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"xref\n0 6\n"
        b"0000000000 65535 f\n0000000009 00000 n\n0000000058 00000 n\n"
        b"0000000115 00000 n\n0000000266 00000 n\n0000000360 00000 n\n"
        b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n441\n%%EOF"
    )
