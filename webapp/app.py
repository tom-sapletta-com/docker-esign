"""Web interface: upload PDF → sign → download."""

import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from flask import Flask, request, send_file, jsonify, render_template_string

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

UPLOAD_DIR = Path("/tmp/uploads")   # writable temp area for incoming files
OUTPUT_DIR = Path("/pdfs/output")   # persistent signed output

HTML = """<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<title>docker-esign — podpisz PDF</title>
<style>
  body { font-family: sans-serif; max-width: 640px; margin: 60px auto; padding: 0 20px; }
  h1 { font-size: 1.4rem; }
  .box { border: 2px dashed #aaa; border-radius: 8px; padding: 40px; text-align: center; cursor: pointer; }
  .box:hover { border-color: #555; }
  input[type=file] { display: none; }
  button { margin-top: 16px; padding: 10px 24px; background: #1a73e8; color: #fff;
           border: none; border-radius: 4px; cursor: pointer; font-size: 1rem; }
  button:hover { background: #1558b0; }
  #status { margin-top: 16px; font-size: .9rem; color: #555; }
  #result a { display: inline-block; margin-top: 16px; padding: 10px 24px;
               background: #34a853; color: #fff; border-radius: 4px; text-decoration: none; }
  .reader { margin-top: 24px; padding: 12px; background: #f1f3f4; border-radius: 6px;
            font-size: .85rem; font-family: monospace; white-space: pre-wrap; }
</style>
</head>
<body>
<h1>docker-esign — podpisywanie PDF kartą e-Dowód</h1>
<div class="box" onclick="document.getElementById('f').click()">
  <div>Kliknij lub przeciągnij plik PDF</div>
  <input type="file" id="f" accept=".pdf" onchange="upload(this)">
</div>
<button onclick="document.getElementById('f').click()">Wybierz plik PDF</button>
<div id="status"></div>
<div id="result"></div>
<div class="reader" id="reader">Sprawdzam czytnik...</div>
<script>
async function upload(input) {
  const file = input.files[0];
  if (!file) return;
  document.getElementById('status').textContent = 'Wysyłam ' + file.name + '...';
  const fd = new FormData();
  fd.append('pdf', file);
  const r = await fetch('/sign', { method: 'POST', body: fd });
  const data = await r.json();
  if (data.download) {
    document.getElementById('status').textContent = 'Gotowe!';
    document.getElementById('result').innerHTML =
      '<a href="' + data.download + '" download>Pobierz podpisany PDF</a>';
  } else {
    document.getElementById('status').textContent = 'Błąd: ' + (data.error || 'nieznany');
  }
}
async function checkReader() {
  const r = await fetch('/reader');
  const data = await r.json();
  document.getElementById('reader').textContent = data.info || data.error;
}
checkReader();
setInterval(checkReader, 5000);
</script>
</body>
</html>"""


@app.get("/")
def index():
    return render_template_string(HTML)


@app.post("/sign")
def sign():
    if "pdf" not in request.files:
        return jsonify(error="Brak pliku"), 400
    f = request.files["pdf"]
    if not f.filename.lower().endswith(".pdf"):
        return jsonify(error="Tylko pliki PDF"), 400

    uid = uuid.uuid4().hex[:8]
    stem = Path(f.filename).stem
    in_name = f"{uid}_{stem}.pdf"
    out_name = f"{uid}_{stem}_signed.pdf"

    in_path = UPLOAD_DIR / in_name
    out_path = OUTPUT_DIR / out_name

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    f.save(in_path)

    ok, msg = _sign_pdf(in_path, out_path)
    if not ok:
        return jsonify(error=msg), 500

    return jsonify(download=f"/download/{out_name}", filename=out_name)


@app.get("/download/<filename>")
def download(filename):
    path = OUTPUT_DIR / filename
    if not path.exists() or not path.resolve().is_relative_to(OUTPUT_DIR.resolve()):
        return jsonify(error="Nie znaleziono"), 404
    return send_file(path, as_attachment=True, download_name=filename)


@app.get("/reader")
def reader_status():
    try:
        r = subprocess.run(
            ["opensc-tool", "--list-readers"],
            capture_output=True, text=True, timeout=5,
        )
        out = (r.stdout + r.stderr).strip()
        return jsonify(info=out[:800] if out else "Brak czytników (opensc-tool)")
    except Exception as e:
        return jsonify(error=str(e))


def _sign_pdf(in_path: Path, out_path: Path):
    """
    Placeholder — replace with actual signing command.
    Currently just copies the file (demo mode without a real signing tool).
    """
    try:
        import shutil
        shutil.copy2(in_path, out_path)
        return True, "ok (demo: kopia bez podpisu — podłącz narzędzie do podpisu)"
    except Exception as e:
        return False, str(e)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
