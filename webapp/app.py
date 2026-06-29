"""docker-esign web interface: upload PDF → sign → validate → preview."""

import sys
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template_string, request, send_file

# Shared signing/validation logic (also used by the CLI entrypoint).
sys.path.insert(0, str(Path(__file__).parent))
import signing  # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

UPLOAD_DIR = Path("/tmp/uploads")
OUTPUT_DIR = Path("/pdfs/output")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    return render_template_string(_HTML)


@app.get("/reader")
def reader_status():
    return jsonify(signing.check_reader())


@app.post("/sign")
def sign():
    if "pdf" not in request.files:
        return jsonify(error="Brak pliku"), 400
    f = request.files["pdf"]
    if not f.filename.lower().endswith(".pdf"):
        return jsonify(error="Tylko pliki PDF są akceptowane"), 400

    pin = request.form.get("pin", "")
    can = request.form.get("can", "")  # Card Access Number for e-Dowód PACE
    uid = uuid.uuid4().hex[:8]
    stem = Path(f.filename).stem
    in_path = UPLOAD_DIR / f"{uid}_{stem}.pdf"
    out_name = f"{uid}_{stem}_signed.pdf"
    out_path = OUTPUT_DIR / out_name

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    f.save(in_path)

    result = signing.process(in_path, out_path, pin=pin, edo_can=can or None)

    return jsonify(
        download=f"/download/{out_name}",
        preview=f"/preview/{out_name}",
        filename=out_name,
        signed=result["signed"],
        qualified=result["qualified"],
        method=result["method"],
        steps=result["steps"],
        validation=result["validation"],
        device=result["device"],
    )


@app.get("/download/<path:filename>")
def download(filename: str):
    path = (OUTPUT_DIR / filename).resolve()
    if not str(path).startswith(str(OUTPUT_DIR.resolve())) or not path.exists():
        return jsonify(error="Nie znaleziono"), 404
    return send_file(path, as_attachment=True, download_name=path.name)


@app.get("/preview/<path:filename>")
def preview(filename: str):
    """Serve PDF inline (for iframe embedding)."""
    path = (OUTPUT_DIR / filename).resolve()
    if not str(path).startswith(str(OUTPUT_DIR.resolve())) or not path.exists():
        return jsonify(error="Nie znaleziono"), 404
    return send_file(path, mimetype="application/pdf", as_attachment=False)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

_HTML = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<title>docker-esign — podpisz PDF</title>
<style>
:root{--green:#34a853;--red:#ea4335;--blue:#1a73e8;--grey:#f1f3f4;--dark:#202124}
*{box-sizing:border-box}
body{font-family:sans-serif;max-width:720px;margin:50px auto;padding:0 20px;color:var(--dark)}
h1{font-size:1.3rem;margin-bottom:4px}
.sub{font-size:.85rem;color:#777;margin-bottom:24px}

/* upload area */
.drop{border:2px dashed #ccc;border-radius:10px;padding:36px;text-align:center;cursor:pointer;transition:.2s}
.drop:hover,.drop.over{border-color:var(--blue);background:#e8f0fe}
input[type=file]{display:none}
.pin-row{display:flex;align-items:center;gap:8px;margin-top:12px}
.pin-row label{font-size:.85rem;white-space:nowrap}
.pin-row input{flex:1;padding:6px 10px;border:1px solid #ccc;border-radius:4px;font-size:.9rem;letter-spacing:2px}
.btn{margin-top:14px;padding:10px 28px;background:var(--blue);color:#fff;border:none;border-radius:5px;cursor:pointer;font-size:1rem}
.btn:hover{background:#1558b0}
.btn:disabled{background:#ccc;cursor:default}

/* steps */
#steps-wrap{margin-top:22px;display:none}
.step{display:flex;align-items:flex-start;gap:10px;padding:9px 12px;border-radius:6px;margin-bottom:6px;background:var(--grey);font-size:.88rem}
.step .icon{font-size:1.1rem;line-height:1.3;flex-shrink:0}
.step .label{font-weight:600;min-width:130px}
.step .msg{color:#555}
.step.ok{background:#e6f4ea}.step.ok .icon::before{content:"✅"}
.step.fail{background:#fce8e6}.step.fail .icon::before{content:"❌"}
.step.warn{background:#fef7e0}.step.warn .icon::before{content:"⚠️"}
.step.pending .icon::before{content:"⏳"}

/* reader badge */
#reader-badge{display:inline-flex;align-items:center;gap:6px;font-size:.8rem;padding:4px 10px;border-radius:20px;background:var(--grey);margin-bottom:14px}
#reader-dot{width:9px;height:9px;border-radius:50%;background:#ccc;flex-shrink:0}
#reader-dot.on{background:var(--green)}#reader-dot.off{background:var(--red)}

/* download btn */
#dl-wrap{display:none;margin-top:14px}
#dl-wrap a{display:inline-block;padding:10px 28px;background:var(--green);color:#fff;border-radius:5px;text-decoration:none;font-size:1rem}
#dl-wrap a:hover{background:#2d9248}

/* preview */
#preview-wrap{display:none;margin-top:18px}
#preview-wrap h2{font-size:1rem;margin-bottom:8px}
#pdf-frame{width:100%;height:640px;border:1px solid #ddd;border-radius:6px}
</style>
</head>
<body>

<h1>docker-esign — podpisywanie PDF kartą e-Dowód</h1>
<p class="sub">Wgraj plik PDF, a serwer podpisze go za pomocą czytnika REINER SCT cyberJack i Twojej karty e-Dowód.</p>

<div id="reader-badge">
  <span id="reader-dot" class="off"></span>
  <span id="reader-text">Sprawdzam czytnik…</span>
</div>

<div class="drop" id="drop" onclick="document.getElementById('f').click()"
     ondragover="event.preventDefault();this.classList.add('over')"
     ondragleave="this.classList.remove('over')"
     ondrop="event.preventDefault();this.classList.remove('over');handleFiles(event.dataTransfer.files)">
  <div>Kliknij lub przeciągnij plik PDF</div>
  <input type="file" id="f" accept=".pdf" onchange="handleFiles(this.files)">
</div>

<div class="pin-row">
  <label for="can">CAN (e-Dowód):</label>
  <input type="text" id="can" maxlength="6" placeholder="6 cyfr z karty" autocomplete="off">
  <label for="pin">PIN:</label>
  <input type="password" id="pin" maxlength="12" placeholder="••••••" autocomplete="off">
</div>

<button class="btn" id="signBtn" onclick="startSign()" disabled>Podpisz PDF</button>

<!-- step-by-step status -->
<div id="steps-wrap">
  <div class="step pending" id="s-device">
    <span class="icon"></span><span class="label">Czytnik kart</span><span class="msg" id="m-device">—</span>
  </div>
  <div class="step pending" id="s-card">
    <span class="icon"></span><span class="label">Karta e-Dowód</span><span class="msg" id="m-card">—</span>
  </div>
  <div class="step pending" id="s-sign">
    <span class="icon"></span><span class="label">Podpisywanie</span><span class="msg" id="m-sign">—</span>
  </div>
  <div class="step pending" id="s-validate">
    <span class="icon"></span><span class="label">Weryfikacja</span><span class="msg" id="m-validate">—</span>
  </div>
</div>

<!-- download -->
<div id="dl-wrap">
  <a id="dl-link" href="#" download>⬇ Pobierz podpisany PDF</a>
</div>

<!-- pdf preview -->
<div id="preview-wrap">
  <h2>Podgląd podpisanego pliku</h2>
  <iframe id="pdf-frame" src=""></iframe>
</div>

<script>
let selectedFile = null;

function handleFiles(files) {
  if (!files || !files[0]) return;
  const f = files[0];
  if (!f.name.toLowerCase().endsWith('.pdf')) {
    alert('Wybierz plik PDF.');
    return;
  }
  selectedFile = f;
  document.querySelector('.drop div').textContent = '📄 ' + f.name;
  document.getElementById('signBtn').disabled = false;
}

async function startSign() {
  if (!selectedFile) return;

  const btn = document.getElementById('signBtn');
  btn.disabled = true;
  btn.textContent = 'Podpisuję…';

  // reset steps
  document.getElementById('steps-wrap').style.display = 'block';
  document.getElementById('dl-wrap').style.display = 'none';
  document.getElementById('preview-wrap').style.display = 'none';
  ['device','card','sign','validate'].forEach(k => setStep(k, 'pending', '…'));

  const fd = new FormData();
  fd.append('pdf', selectedFile);
  const pin = document.getElementById('pin').value;
  const can = document.getElementById('can').value;
  if (pin) fd.append('pin', pin);
  if (can) fd.append('can', can);

  try {
    const r = await fetch('/sign', { method: 'POST', body: fd });
    if (!r.ok) {
      const err = await r.json().catch(() => ({error: 'Nieznany błąd serwera'}));
      alert('Błąd: ' + (err.error || r.statusText));
      btn.disabled = false; btn.textContent = 'Podpisz PDF';
      return;
    }
    const data = await r.json();

    // fill steps
    (data.steps || []).forEach(s => {
      const cls = s.ok ? 'ok' : (s.step === 'validate' ? 'warn' : 'fail');
      setStep(s.step, cls, s.message);
    });

    // download button
    document.getElementById('dl-link').href = data.download;
    document.getElementById('dl-wrap').style.display = 'block';

    // PDF preview
    if (data.preview) {
      document.getElementById('pdf-frame').src = data.preview;
      document.getElementById('preview-wrap').style.display = 'block';
    }

  } catch(e) {
    alert('Błąd połączenia: ' + e);
  }

  btn.disabled = false;
  btn.textContent = 'Podpisz PDF';
}

function setStep(key, cls, msg) {
  const el = document.getElementById('s-' + key);
  if (!el) return;
  el.className = 'step ' + cls;
  document.getElementById('m-' + key).textContent = msg;
}

// Reader status badge polling
async function pollReader() {
  try {
    const r = await fetch('/reader');
    const d = await r.json();
    const dot = document.getElementById('reader-dot');
    const txt = document.getElementById('reader-text');
    if (d.card_present) {
      dot.className = 'on'; txt.textContent = 'Karta e-Dowód wykryta';
    } else if (d.connected) {
      dot.className = 'off'; txt.textContent = (d.reader_name || 'Czytnik') + ' — brak karty';
    } else {
      dot.className = 'off'; txt.textContent = 'Brak czytnika';
    }
  } catch(_) {}
}
pollReader();
setInterval(pollReader, 6000);
</script>
</body>
</html>"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
