"""End-to-end tests for the docker-esign web interface.

Tests are ordered to run top-to-bottom (session-scoped container is reused).
Each test covers one HTTP endpoint or one logical flow.
"""
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _get(url: str, timeout: int = 10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read(), dict(r.headers)


def _post_multipart(url: str, field: str, filename: str, data: bytes, timeout: int = 15):
    """POST multipart/form-data with one file field."""
    boundary = b"----E2EBoundary1234"
    body = (
        b"--" + boundary + b"\r\n"
        b'Content-Disposition: form-data; name="' + field.encode() + b'"; '
        b'filename="' + filename.encode() + b'"\r\n'
        b"Content-Type: application/pdf\r\n\r\n"
        + data
        + b"\r\n--" + boundary + b"--\r\n"
    )
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary.decode()}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(), dict(r.headers)


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------

class TestHomepage:
    def test_returns_200(self, container):
        status, _, _ = _get(f"{container}/")
        assert status == 200

    def test_content_type_html(self, container):
        _, _, headers = _get(f"{container}/")
        assert "text/html" in headers.get("Content-Type", "")

    def test_contains_upload_form(self, container):
        _, body, _ = _get(f"{container}/")
        assert b"<input" in body and b'type="file"' in body.lower() or b"type=file" in body.lower()

    def test_page_has_sign_endpoint(self, container):
        _, body, _ = _get(f"{container}/")
        assert b"/sign" in body

    def test_page_has_polish_title(self, container):
        _, body, _ = _get(f"{container}/")
        assert "podpisz".encode() in body.lower() or "esign".encode() in body.lower()


# ---------------------------------------------------------------------------
# GET /reader
# ---------------------------------------------------------------------------

class TestReaderStatus:
    def test_returns_200(self, container):
        status, _, _ = _get(f"{container}/reader")
        assert status == 200

    def test_returns_json(self, container):
        _, body, headers = _get(f"{container}/reader")
        assert "application/json" in headers.get("Content-Type", "")
        data = json.loads(body)
        assert isinstance(data, dict)

    def test_has_info_or_error_key(self, container):
        _, body, _ = _get(f"{container}/reader")
        data = json.loads(body)
        assert "info" in data or "error" in data


# ---------------------------------------------------------------------------
# POST /sign — upload PDF
# ---------------------------------------------------------------------------

class TestSignEndpoint:
    def test_upload_valid_pdf_returns_200(self, container, minimal_pdf):
        status, _, _ = _post_multipart(
            f"{container}/sign", "pdf", "sample.pdf", minimal_pdf
        )
        assert status == 200

    def test_upload_returns_json_with_download_key(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "sample.pdf", minimal_pdf
        )
        data = json.loads(body)
        assert "download" in data, f"Expected 'download' key, got: {data}"

    def test_download_url_starts_with_slash(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "myfile.pdf", minimal_pdf
        )
        data = json.loads(body)
        assert data["download"].startswith("/download/")

    def test_filename_in_response(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "myfile.pdf", minimal_pdf
        )
        data = json.loads(body)
        assert "filename" in data
        assert data["filename"].endswith(".pdf")

    def test_upload_non_pdf_returns_400(self, container):
        try:
            status, body, _ = _post_multipart(
                f"{container}/sign", "pdf", "evil.txt", b"not a pdf"
            )
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
        assert status == 400
        data = json.loads(body)
        assert "error" in data

    def test_missing_field_returns_400(self, container):
        req = urllib.request.Request(
            f"{container}/sign",
            data=b"",
            headers={"Content-Type": "multipart/form-data; boundary=x"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                status, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
        assert status == 400

    def test_signed_filename_contains_input_stem(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "my_document.pdf", minimal_pdf
        )
        data = json.loads(body)
        assert "my_document" in data["filename"]

    def test_signed_filename_has_signed_suffix(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "contract.pdf", minimal_pdf
        )
        data = json.loads(body)
        assert "_signed" in data["filename"]


# ---------------------------------------------------------------------------
# GET /download/<filename>  (uses artifact from upload above)
# ---------------------------------------------------------------------------

class TestDownloadEndpoint:
    def _upload_and_get_url(self, container, minimal_pdf) -> str:
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "testfile.pdf", minimal_pdf
        )
        return json.loads(body)["download"]

    def test_download_returns_200(self, container, minimal_pdf):
        url = self._upload_and_get_url(container, minimal_pdf)
        status, _, _ = _get(f"{container}{url}")
        assert status == 200

    def test_download_content_type_pdf(self, container, minimal_pdf):
        url = self._upload_and_get_url(container, minimal_pdf)
        _, _, headers = _get(f"{container}{url}")
        ct = headers.get("Content-Type", "")
        assert "pdf" in ct or "octet-stream" in ct

    def test_download_body_is_pdf(self, container, minimal_pdf):
        url = self._upload_and_get_url(container, minimal_pdf)
        _, body, _ = _get(f"{container}{url}")
        assert body.startswith(b"%PDF-"), "Response body is not a PDF"

    def test_download_nonexistent_returns_404(self, container):
        try:
            status, _, _ = _get(f"{container}/download/no_such_file.pdf")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 404

    def test_path_traversal_blocked(self, container):
        """Ensure ../etc/passwd style paths are rejected."""
        try:
            status, _, _ = _get(f"{container}/download/../../etc/passwd")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status in (400, 404, 405)

    def test_download_size_matches_upload(self, container, minimal_pdf):
        url = self._upload_and_get_url(container, minimal_pdf)
        _, body, _ = _get(f"{container}{url}")
        assert len(body) == len(minimal_pdf), (
            f"Download size {len(body)} != upload size {len(minimal_pdf)}"
        )


# ---------------------------------------------------------------------------
# Full flow: upload → download (round-trip)
# ---------------------------------------------------------------------------

class TestFullFlow:
    def test_round_trip_produces_valid_pdf(self, container, minimal_pdf):
        # upload
        _, sign_body, _ = _post_multipart(
            f"{container}/sign", "pdf", "roundtrip.pdf", minimal_pdf
        )
        data = json.loads(sign_body)
        assert "download" in data

        # download
        _, pdf_bytes, _ = _get(f"{container}{data['download']}")
        assert pdf_bytes.startswith(b"%PDF-"), "Downloaded file is not a valid PDF"
        assert b"%%EOF" in pdf_bytes, "PDF missing %%EOF marker"

    def test_multiple_uploads_do_not_conflict(self, container, minimal_pdf):
        urls = []
        for i in range(3):
            _, body, _ = _post_multipart(
                f"{container}/sign", "pdf", f"file_{i}.pdf", minimal_pdf
            )
            urls.append(json.loads(body)["download"])

        # all URLs must be unique
        assert len(set(urls)) == 3, "Duplicate download URLs for different uploads"

        # all are downloadable
        for url in urls:
            _, pdf, _ = _get(f"{container}{url}")
            assert pdf.startswith(b"%PDF-")

    def test_output_file_on_host(self, container, minimal_pdf):
        _, body, _ = _post_multipart(
            f"{container}/sign", "pdf", "host_check.pdf", minimal_pdf
        )
        filename = json.loads(body)["filename"]
        host_path = Path("/home/tom/github/tom-sapletta-com/docker-esign/pdfs/output") / filename
        assert host_path.exists(), f"Signed PDF not found on host at {host_path}"
        assert host_path.stat().st_size > 0
