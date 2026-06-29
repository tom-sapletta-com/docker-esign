"""Lightweight upload service for docker-esign noVNC mode.

Runs on :5000 alongside eDOSign (noVNC :6080).
- PUT/POST /upload  → save PDF to /pdfs/input/  (eDOSign opens it from there)
- GET  /files       → JSON list of input + signed output files
- GET  /download/<f>→ serve signed PDF from /pdfs/output/
- GET  /            → drag-and-drop UI
"""

from pathlib import Path
from flask import Flask, jsonify, request, send_file, render_template_string

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100 MB

INPUT_DIR  = Path("/pdfs/input")
OUTPUT_DIR = Path("/pdfs/output")


@app.post("/upload")
def upload():
    if "pdf" not in request.files:
        return jsonify(error="Brak pliku (pole: pdf)"), 400
    f = request.files["pdf"]
    name = Path(f.filename).name
    if not name.lower().endswith(".pdf"):
        return jsonify(error="Tylko pliki PDF"), 400
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = INPUT_DIR / name
    f.save(dest)
    return jsonify(ok=True, filename=name, path=str(dest)), 201


@app.get("/files")
def files():
    def _info(p: Path) -> dict:
        s = p.stat()
        return {"name": p.name, "size": s.st_size, "mtime": int(s.st_mtime)}

    inp  = sorted([_info(p) for p in INPUT_DIR.glob("*.pdf")],  key=lambda x: -x["mtime"]) if INPUT_DIR.exists()  else []
    out  = sorted([_info(p) for p in OUTPUT_DIR.glob("*.pdf")], key=lambda x: -x["mtime"]) if OUTPUT_DIR.exists() else []
    return jsonify(input=inp, output=out)


@app.get("/download/<path:filename>")
def download(filename: str):
    path = (OUTPUT_DIR / filename).resolve()
    if not str(path).startswith(str(OUTPUT_DIR.resolve())) or not path.exists():
        return jsonify(error="Nie znaleziono"), 404
    return send_file(path, as_attachment=True, download_name=path.name)


@app.get("/")
def index():
    return render_template_string(_HTML)


_HTML = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<title>Upload PDF → eDOSign</title>
<style>
:root{--blue:#1a73e8;--green:#34a853;--red:#ea4335;--grey:#f1f3f4;--dark:#202124}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:sans-serif;background:#fff;color:var(--dark);padding:24px;max-width:860px;margin:0 auto}
h1{font-size:1.25rem;margin-bottom:4px}
.sub{font-size:.82rem;color:#777;margin-bottom:20px}

/* drop zone */
.drop{border:2px dashed #ccc;border-radius:10px;padding:32px 20px;text-align:center;cursor:pointer;transition:.18s;margin-bottom:16px}
.drop:hover,.drop.over{border-color:var(--blue);background:#e8f0fe}
.drop.ok{border-color:var(--green);background:#e6f4ea}
.drop.ok::before{content:"✅ "}
.drop input{display:none}
.btn{display:inline-block;padding:9px 24px;background:var(--blue);color:#fff;border:none;border-radius:5px;cursor:pointer;font-size:.95rem}
.btn:hover{background:#1558b0}
.btn:disabled{background:#ccc;cursor:default}

/* link to vnc */
.vnc-link{display:inline-flex;align-items:center;gap:6px;font-size:.82rem;
  padding:5px 12px;border-radius:20px;background:#fef7e0;color:#8a6000;
  text-decoration:none;border:1px solid #f5c842;margin-bottom:20px}
.vnc-link:hover{background:#fdeea5}

/* file lists */
.cols{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:8px}
@media(max-width:600px){.cols{grid-template-columns:1fr}}
.panel{background:var(--grey);border-radius:8px;padding:14px}
.panel h2{font-size:.9rem;margin-bottom:10px;color:#555}
.file-item{display:flex;align-items:center;justify-content:space-between;
  padding:6px 8px;background:#fff;border-radius:5px;margin-bottom:5px;font-size:.82rem}
.file-item .fname{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-right:8px}
.file-item .fsize{color:#999;white-space:nowrap;font-size:.75rem;margin-right:8px}
.dl-btn{font-size:.75rem;padding:3px 9px;background:var(--green);color:#fff;
  border:none;border-radius:4px;cursor:pointer;text-decoration:none;white-space:nowrap}
.dl-btn:hover{background:#2d9248}
.empty{font-size:.8rem;color:#aaa;text-align:center;padding:14px 0}

/* toast */
#toast{position:fixed;bottom:24px;right:24px;background:#333;color:#fff;
  padding:10px 18px;border-radius:7px;font-size:.88rem;opacity:0;
  transition:opacity .3s;pointer-events:none}
#toast.show{opacity:1}
</style>
</head>
<body>

<h1>Upload PDF → eDOSign</h1>
<p class="sub">Wgraj plik PDF — pojawi się w <code>/pdfs/input/</code> i będziesz mógł go otworzyć w eDOSign przez noVNC.</p>

<a class="vnc-link" href="http://localhost:6080/vnc.html" target="_blank">
  🖥 Otwórz eDOSign (noVNC) →
</a>

<div class="drop" id="drop" onclick="document.getElementById('fi').click()"
     ondragover="ev.preventDefault();this.classList.add('over')"
     ondragleave="this.classList.remove('over')"
     ondrop="ev.preventDefault();this.classList.remove('over');handleFiles(ev.dataTransfer.files)">
  <div id="drop-label">Kliknij lub przeciągnij plik PDF</div>
  <input type="file" id="fi" accept=".pdf" multiple onchange="handleFiles(this.files)">
</div>
<button class="btn" id="uploadBtn" onclick="startUpload()" disabled>Wyślij do /pdfs/input/</button>

<div class="cols" style="margin-top:22px">
  <div class="panel">
    <h2>📥 /pdfs/input/ — do podpisania</h2>
    <div id="list-input"><div class="empty">ładowanie…</div></div>
  </div>
  <div class="panel">
    <h2>📤 /pdfs/output/ — podpisane</h2>
    <div id="list-output"><div class="empty">ładowanie…</div></div>
  </div>
</div>

<div id="toast"></div>

<script>
let pendingFiles = [];

function handleFiles(files) {
  const pdfs = [...files].filter(f => f.name.toLowerCase().endsWith('.pdf'));
  if (!pdfs.length) { toast('Wybierz pliki PDF', 'err'); return; }
  pendingFiles = pdfs;
  document.getElementById('drop-label').textContent = pdfs.map(f => f.name).join(', ');
  document.getElementById('drop').classList.add('ok');
  document.getElementById('uploadBtn').disabled = false;
}

async function startUpload() {
  if (!pendingFiles.length) return;
  const btn = document.getElementById('uploadBtn');
  btn.disabled = true; btn.textContent = 'Wysyłam…';

  for (const file of pendingFiles) {
    const fd = new FormData();
    fd.append('pdf', file);
    try {
      const r = await fetch('/upload', {method:'POST', body:fd});
      const d = await r.json();
      if (r.ok) toast('✅ ' + d.filename + ' → /pdfs/input/');
      else       toast('❌ ' + (d.error || 'błąd'), 'err');
    } catch(e) { toast('❌ ' + e, 'err'); }
  }

  pendingFiles = [];
  document.getElementById('drop-label').textContent = 'Kliknij lub przeciągnij plik PDF';
  document.getElementById('drop').classList.remove('ok');
  btn.textContent = 'Wyślij do /pdfs/input/';
  loadFiles();
}

function fmtSize(b) {
  if (b < 1024) return b + ' B';
  if (b < 1048576) return (b/1024).toFixed(1) + ' KB';
  return (b/1048576).toFixed(1) + ' MB';
}

async function loadFiles() {
  try {
    const r = await fetch('/files');
    const d = await r.json();
    renderList('list-input',  d.input,  false);
    renderList('list-output', d.output, true);
  } catch(_) {}
}

function renderList(id, items, withDl) {
  const el = document.getElementById(id);
  if (!items || !items.length) { el.innerHTML = '<div class="empty">brak plików</div>'; return; }
  el.innerHTML = items.map(f => `
    <div class="file-item">
      <span class="fname" title="${f.name}">📄 ${f.name}</span>
      <span class="fsize">${fmtSize(f.size)}</span>
      ${withDl ? `<a class="dl-btn" href="/download/${encodeURIComponent(f.name)}" download>⬇ pobierz</a>` : ''}
    </div>`).join('');
}

function toast(msg, type) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.background = type === 'err' ? '#c62828' : '#1e7e34';
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 3500);
}

loadFiles();
setInterval(loadFiles, 4000);
</script>
</body>
</html>"""


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
