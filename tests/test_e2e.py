"""End-to-end tests for docker-esign web interface.

Covers: homepage, reader status, upload/sign flow (including step validation),
download, path-traversal safety, inline preview, full round-trip, and
output file visibility on the host filesystem.

Run against a live container:
    pytest tests/ -v
The conftest.py fixture starts Docker if nothing is running on :5000.
"""
import json
import urllib.error
import urllib.request
from pathlib import Path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _get(url: str, timeout: int = 10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read(), dict(r.headers)


def _post_form(url: str, files: dict | None = None, fields: dict | None = None, timeout: int = 20):
    """POST multipart/form-data with file and optional text fields."""
    boundary = b"----E2EBoundary7777"
    body = b""

    for name, (filename, data) in (files or {}).items():
        body += (
            b"--" + boundary + b"\r\n"
            b'Content-Disposition: form-data; name="' + name.encode() + b'"; '
            b'filename="' + filename.encode() + b'"\r\n'
            b"Content-Type: application/pdf\r\n\r\n"
            + data + b"\r\n"
        )

    for name, value in (fields or {}).items():
        body += (
            b"--" + boundary + b"\r\n"
            b'Content-Disposition: form-data; name="' + name.encode() + b'"\r\n\r\n'
            + value.encode() + b"\r\n"
        )

    body += b"--" + boundary + b"--\r\n"

    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary.decode()}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), {}


def _upload(container: str, pdf: bytes, filename: str = "test.pdf", pin: str = ""):
    files = {"pdf": (filename, pdf)}
    fields = {"pin": pin} if pin else {}
    status, body, _ = _post_form(f"{container}/sign", files=files, fields=fields)
    return status, json.loads(body)


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------

class TestHomepage:
    def test_returns_200(self, container):
        status, _, _ = _get(f"{container}/")
        assert status == 200

    def test_content_type_html(self, container):
        _, _, h = _get(f"{container}/")
        assert "text/html" in h.get("Content-Type", "")

    def test_contains_upload_input(self, container):
        _, body, _ = _get(f"{container}/")
        assert b'type="file"' in body or b"type=file" in body.lower()

    def test_has_sign_endpoint_reference(self, container):
        _, body, _ = _get(f"{container}/")
        assert b"/sign" in body

    def test_has_polish_heading(self, container):
        _, body, _ = _get(f"{container}/")
        text = body.lower()
        assert b"podpisz" in text or b"esign" in text

    def test_has_pdf_preview_element(self, container):
        _, body, _ = _get(f"{container}/")
        assert b"iframe" in body or b"embed" in body or b"pdf-frame" in body

    def test_has_pin_field(self, container):
        _, body, _ = _get(f"{container}/")
        assert b'type="password"' in body or b"pin" in body.lower()

    def test_has_reader_status_element(self, container):
        _, body, _ = _get(f"{container}/")
        assert b"reader" in body.lower() or b"czytnik" in body.lower()


# ---------------------------------------------------------------------------
# GET /reader
# ---------------------------------------------------------------------------

class TestReaderStatus:
    def test_returns_200(self, container):
        status, _, _ = _get(f"{container}/reader")
        assert status == 200

    def test_returns_json(self, container):
        _, body, h = _get(f"{container}/reader")
        assert "application/json" in h.get("Content-Type", "")
        data = json.loads(body)
        assert isinstance(data, dict)

    def test_has_connected_key(self, container):
        _, body, _ = _get(f"{container}/reader")
        data = json.loads(body)
        assert "connected" in data
        assert isinstance(data["connected"], bool)

    def test_has_card_present_key(self, container):
        _, body, _ = _get(f"{container}/reader")
        data = json.loads(body)
        assert "card_present" in data
        assert isinstance(data["card_present"], bool)

    def test_has_output_key(self, container):
        _, body, _ = _get(f"{container}/reader")
        data = json.loads(body)
        assert "output" in data

    def test_card_requires_connected(self, container):
        """card_present=True is only valid when connected=True."""
        _, body, _ = _get(f"{container}/reader")
        data = json.loads(body)
        if data["card_present"]:
            assert data["connected"], "card_present=True but connected=False is contradictory"


# ---------------------------------------------------------------------------
# POST /sign — response structure
# ---------------------------------------------------------------------------

class TestSignResponse:
    def test_upload_returns_200(self, container, minimal_pdf):
        status, data = _upload(container, minimal_pdf)
        assert status == 200, f"Expected 200, got {status}: {data}"

    def test_has_download_key(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "download" in data

    def test_has_preview_key(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "preview" in data, f"Missing 'preview' key: {data}"

    def test_has_filename_key(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "filename" in data

    def test_has_signed_key(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "signed" in data
        assert isinstance(data["signed"], bool)

    def test_has_steps_list(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "steps" in data
        assert isinstance(data["steps"], list)
        assert len(data["steps"]) >= 4, f"Expected ≥4 steps, got {data['steps']}"

    def test_has_validation_dict(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "validation" in data
        v = data["validation"]
        assert "valid_pdf" in v
        assert "signatures_found" in v
        assert "message" in v

    def test_has_device_dict(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "device" in data
        assert "connected" in data["device"]
        assert "card_present" in data["device"]

    def test_download_url_format(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert data["download"].startswith("/download/")

    def test_preview_url_format(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert data["preview"].startswith("/preview/")

    def test_filename_has_input_stem(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf, filename="my_contract.pdf")
        assert "my_contract" in data["filename"]

    def test_filename_has_signed_suffix(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "_signed" in data["filename"]


# ---------------------------------------------------------------------------
# Steps structure validation
# ---------------------------------------------------------------------------

class TestSignSteps:
    EXPECTED_STEPS = {"device", "card", "sign", "validate"}

    def _steps_map(self, container, minimal_pdf) -> dict:
        _, data = _upload(container, minimal_pdf)
        return {s["step"]: s for s in data["steps"]}

    def test_all_expected_steps_present(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        missing = self.EXPECTED_STEPS - set(steps.keys())
        assert not missing, f"Missing steps: {missing}"

    def test_each_step_has_ok_bool(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        for key, step in steps.items():
            assert "ok" in step, f"Step '{key}' missing 'ok'"
            assert isinstance(step["ok"], bool), f"Step '{key}' ok is not bool"

    def test_each_step_has_message(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        for key, step in steps.items():
            assert "message" in step and step["message"], f"Step '{key}' has empty message"

    def test_each_step_has_label(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        for key, step in steps.items():
            assert "label" in step and step["label"], f"Step '{key}' has empty label"

    def test_device_step_is_bool(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        assert isinstance(steps["device"]["ok"], bool)

    def test_validate_step_message_non_empty(self, container, minimal_pdf):
        steps = self._steps_map(container, minimal_pdf)
        assert len(steps["validate"]["message"]) > 5

    def test_no_card_means_not_qualified(self, container, minimal_pdf):
        """Without a real card, signing can still succeed via software fallback,
        but it must not be a qualified (pkcs11) signature."""
        _, data = _upload(container, minimal_pdf)
        steps = {s["step"]: s for s in data["steps"]}
        if not steps["card"]["ok"]:
            assert data["qualified"] is False, "qualified=True but card was absent"


# ---------------------------------------------------------------------------
# Validation result
# ---------------------------------------------------------------------------

class TestValidation:
    def test_valid_pdf_is_true(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert data["validation"]["valid_pdf"] is True

    def test_signatures_found_is_int(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert isinstance(data["validation"]["signatures_found"], int)

    def test_signed_pdf_has_embedded_signature(self, container, minimal_pdf):
        """Software fallback produces a REAL signature → at least one ByteRange."""
        _, data = _upload(container, minimal_pdf)
        if data["signed"]:
            assert data["validation"]["signatures_found"] >= 1

    def test_software_signature_is_intact(self, container, minimal_pdf):
        """A software-cert signature must validate as intact (valid), if not qualified."""
        _, data = _upload(container, minimal_pdf)
        if data["signed"] and data.get("method") == "software":
            v = data["validation"]
            assert v["signature_valid"] is True
            assert v["signature_intact"] is True
            # self-signed demo cert → not trusted
            assert v["trusted"] in (False, None)

    def test_validation_message_non_empty(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert data["validation"]["message"]

    def test_endesive_crosscheck_agrees(self, container, minimal_pdf):
        """endesive (independent validator) must corroborate pyhanko's integrity verdict."""
        _, data = _upload(container, minimal_pdf)
        v = data["validation"]
        if data.get("method") == "software" and v.get("endesive"):
            assert v["endesive"]["hash_ok"] is True
            assert v["endesive"]["signature_ok"] is True
            # both libraries agree the signature is intact
            assert v["endesive"]["hash_ok"] == v["signature_intact"]

    def test_response_has_method_and_qualified(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        assert "method" in data
        assert data["method"] in ("pkcs11", "software", "copy", "none")
        assert "qualified" in data
        assert isinstance(data["qualified"], bool)


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

class TestErrorHandling:
    def test_non_pdf_returns_400(self, container):
        status, data = _upload(container, b"hello world", filename="doc.txt")
        assert status == 400
        assert "error" in data

    def test_missing_file_field_returns_400(self, container):
        req = urllib.request.Request(
            f"{container}/sign",
            data=b"--x--\r\n",
            headers={"Content-Type": "multipart/form-data; boundary=x"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                status = r.status
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 400

    def test_empty_pdf_extension_but_wrong_content(self, container):
        """File with .pdf extension but non-PDF content should still upload (no magic check)."""
        status, data = _upload(container, b"not a real pdf", filename="fake.pdf")
        # We accept it (extension check only) but validation.valid_pdf will be False
        if status == 200:
            assert data["validation"]["valid_pdf"] is False


# ---------------------------------------------------------------------------
# GET /download
# ---------------------------------------------------------------------------

class TestDownload:
    def _get_download_url(self, container, minimal_pdf) -> str:
        _, data = _upload(container, minimal_pdf)
        return data["download"]

    def test_returns_200(self, container, minimal_pdf):
        url = self._get_download_url(container, minimal_pdf)
        status, _, _ = _get(f"{container}{url}")
        assert status == 200

    def test_content_type_pdf(self, container, minimal_pdf):
        url = self._get_download_url(container, minimal_pdf)
        _, _, h = _get(f"{container}{url}")
        ct = h.get("Content-Type", "")
        assert "pdf" in ct or "octet-stream" in ct

    def test_body_starts_with_pdf_header(self, container, minimal_pdf):
        url = self._get_download_url(container, minimal_pdf)
        _, body, _ = _get(f"{container}{url}")
        assert body.startswith(b"%PDF-"), "Downloaded file is not a PDF"

    def test_body_has_eof_marker(self, container, minimal_pdf):
        url = self._get_download_url(container, minimal_pdf)
        _, body, _ = _get(f"{container}{url}")
        assert b"%%EOF" in body

    def test_nonexistent_returns_404(self, container):
        try:
            status, _, _ = _get(f"{container}/download/no_such_file_xyz.pdf")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 404

    def test_path_traversal_blocked(self, container):
        try:
            status, _, _ = _get(f"{container}/download/../../etc/passwd")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status in (400, 404, 405)

    def test_signed_size_relative_to_upload(self, container, minimal_pdf):
        """A real signature ADDS bytes; a plain copy keeps the same size."""
        _, data = _upload(container, minimal_pdf, filename="sizecheck.pdf")
        _, body, _ = _get(f"{container}{data['download']}")
        if data.get("method") == "copy":
            assert len(body) == len(minimal_pdf)
        else:
            # signed PDF embeds a CMS signature → strictly larger than the input
            assert len(body) > len(minimal_pdf), (
                f"signed output ({len(body)}) not larger than input ({len(minimal_pdf)})"
            )


# ---------------------------------------------------------------------------
# GET /preview
# ---------------------------------------------------------------------------

class TestPreview:
    def test_preview_returns_200(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        status, _, _ = _get(f"{container}{data['preview']}")
        assert status == 200

    def test_preview_content_type_is_pdf(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        _, _, h = _get(f"{container}{data['preview']}")
        ct = h.get("Content-Type", "")
        assert "application/pdf" in ct, f"Expected application/pdf, got: {ct}"

    def test_preview_no_attachment_disposition(self, container, minimal_pdf):
        """Preview must be inline so browsers render it in an iframe."""
        _, data = _upload(container, minimal_pdf)
        _, _, h = _get(f"{container}{data['preview']}")
        cd = h.get("Content-Disposition", "")
        assert "attachment" not in cd.lower(), f"Preview returned attachment header: {cd}"

    def test_preview_body_is_valid_pdf(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        _, body, _ = _get(f"{container}{data['preview']}")
        assert body.startswith(b"%PDF-")

    def test_preview_nonexistent_returns_404(self, container):
        try:
            status, _, _ = _get(f"{container}/preview/nonexistent.pdf")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 404

    def test_preview_path_traversal_blocked(self, container):
        try:
            status, _, _ = _get(f"{container}/preview/../../etc/passwd")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status in (400, 404, 405)


# ---------------------------------------------------------------------------
# Full flow
# ---------------------------------------------------------------------------

class TestFullFlow:
    def test_round_trip_download_is_valid_pdf(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf, filename="roundtrip.pdf")
        assert "download" in data
        _, body, _ = _get(f"{container}{data['download']}")
        assert body.startswith(b"%PDF-")
        assert b"%%EOF" in body

    def test_round_trip_preview_is_valid_pdf(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf, filename="rt_preview.pdf")
        _, body, _ = _get(f"{container}{data['preview']}")
        assert body.startswith(b"%PDF-")

    def test_multiple_concurrent_uploads_unique_urls(self, container, minimal_pdf):
        results = [_upload(container, minimal_pdf, filename=f"f{i}.pdf") for i in range(5)]
        downloads = [d["download"] for _, d in results]
        previews = [d["preview"] for _, d in results]
        assert len(set(downloads)) == 5, "Duplicate download URLs"
        assert len(set(previews)) == 5, "Duplicate preview URLs"

    def test_output_visible_on_host(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf, filename="hostcheck.pdf")
        host_path = Path("/home/tom/github/tom-sapletta-com/docker-esign/pdfs/output") / data["filename"]
        assert host_path.exists(), f"File not found on host: {host_path}"
        assert host_path.stat().st_size > 0

    def test_download_and_preview_are_identical(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        _, dl_body, _ = _get(f"{container}{data['download']}")
        _, pr_body, _ = _get(f"{container}{data['preview']}")
        assert dl_body == pr_body, "Download and preview return different bytes"

    def test_steps_all_have_expected_keys(self, container, minimal_pdf):
        _, data = _upload(container, minimal_pdf)
        for step in data["steps"]:
            for key in ("step", "label", "ok", "message"):
                assert key in step, f"Step {step.get('step')} missing key '{key}'"

    def test_not_qualified_without_card(self, container, minimal_pdf):
        """Without a real card, the signature can never be qualified (pkcs11)."""
        _, data = _upload(container, minimal_pdf)
        steps = {s["step"]: s for s in data["steps"]}
        if not steps.get("card", {}).get("ok"):
            assert data["qualified"] is False
            assert data["method"] != "pkcs11"

    def test_software_fallback_signs_without_card(self, container, minimal_pdf):
        """Even without a card, the software fallback should produce a signature."""
        _, data = _upload(container, minimal_pdf)
        steps = {s["step"]: s for s in data["steps"]}
        if not steps.get("card", {}).get("ok"):
            # software fallback signs; only a malformed PDF would drop to copy
            assert data["method"] in ("software", "copy")
            if data["method"] == "software":
                assert data["signed"] is True
