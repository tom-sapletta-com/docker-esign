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
    """Structurally valid PDF-1.7 with correct xref offsets (signable by pyhanko)."""
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]"
        b"/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length 58>>\nstream\nBT /F1 16 Tf 40 120 Td (docker-esign test PDF) Tj ET\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    n = len(objs) + 1
    out += f"xref\n0 {n}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<</Size {n}/Root 1 0 R>>\nstartxref\n{xref_pos}\n%%EOF".encode()
    return bytes(out)
