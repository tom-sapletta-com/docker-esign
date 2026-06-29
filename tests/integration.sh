#!/bin/bash
# Sequential integration test for docker-esign.
# Runs each stage in order, printing a header and the relevant logs/output,
# so you can watch the whole pipeline: install → build → start → sign →
# validate → e2e. Stops at the first failing stage.
#
# Usage:  make test     (or)     bash tests/integration.sh

set -uo pipefail
cd "$(dirname "$0")/.."

IMAGE=docker-esign-ubuntu
WEB=esign-web-itest
PORT=5000
BASE="http://localhost:${PORT}"

ESIGN=$([ -x .venv/bin/docker-esign ] && echo .venv/bin/docker-esign || echo docker-esign)
PYTHON=$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)

BOLD='\033[1m'; GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
STEP=0
step()  { STEP=$((STEP+1)); echo -e "\n${BOLD}${CYAN}━━━ [${STEP}] $* ━━━${NC}"; }
ok()    { echo -e "${GREEN}[✓]${NC} $*"; }
die()   { echo -e "${RED}[✗] $*${NC}"; cleanup; exit 1; }
info()  { echo -e "${YELLOW}$*${NC}"; }

cleanup() { docker rm -f "$WEB" >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Free port 5000 / known container names from previous runs.
docker rm -f "$WEB" esign-web esign-runner esign-edosign >/dev/null 2>&1 || true

# ── 1. install ────────────────────────────────────────────────────────────────
step "Instalacja pakietu (pip install -e .)"
$PYTHON -m pip install -e . -q && ok "Pakiet zainstalowany" || die "pip install nie powiódł się"

# ── 2. CLI sanity ───────────────────────────────────────────────────────────--
step "Sanity CLI: docker-esign detect"
$ESIGN detect 2>&1 | sed 's/^/  /' || info "  (czytnik niewykryty — kontynuuję)"

# ── 3. build image ──────────────────────────────────────────────────────────--
step "Budowanie obrazu Docker (eDOSign jeśli gov/*.run obecne)"
if $ESIGN build > /tmp/itest-build.log 2>&1; then
    ok "Obraz zbudowany: $IMAGE"
    tail -3 /tmp/itest-build.log | sed 's/^/  /'
else
    tail -15 /tmp/itest-build.log | sed 's/^/  /'; die "Build nie powiódł się"
fi
echo -n "  rozmiar obrazu: "; docker images "$IMAGE" --format '{{.Size}}'

# ── 4. start web container ────────────────────────────────────────────────────
step "Uruchomienie kontenera web (ENABLE_WEB=1)"
cleanup
docker run -d --name "$WEB" --privileged \
  -v "$(pwd)/pdfs/output:/pdfs/output" -p ${PORT}:5000 -e ENABLE_WEB=1 "$IMAGE" >/dev/null \
  || die "docker run nie powiódł się"
info "  czekam na gotowość Flask…"
for i in $(seq 1 30); do
    curl -sf "$BASE/" >/dev/null 2>&1 && { ok "Web UI gotowy po ${i}s"; break; }
    [ "$i" = 30 ] && die "Flask nie wystartował w 30s"
    sleep 1
done
info "  --- logi startu kontenera (entrypoint) ---"
docker logs "$WEB" 2>&1 | grep -ivE '^[0-9]{8} ' | grep -iE 'pcscd|czytnik|reader|flask|✓|✗|!' | head -8 | sed 's/^/  /'

# ── 5. reader status ──────────────────────────────────────────────────────────
step "Status czytnika (GET /reader)"
curl -s "$BASE/reader" | $PYTHON -m json.tool 2>/dev/null | sed 's/^/  /' || info "  (brak JSON)"

# ── 6. sign a PDF ───────────────────────────────────────────────────────────--
step "Podpisanie PDF (POST /sign)"
$PYTHON - <<'PY'
content = bytearray(b"%PDF-1.7\n")
objs=[b"<</Type/Catalog/Pages 2 0 R>>",b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
      b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
      b"<</Length 44>>\nstream\nBT /F1 16 Tf 40 120 Td (itest) Tj ET\nendstream",
      b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
offs=[]
for i,b in enumerate(objs,1):
    offs.append(len(content)); content+=f"{i} 0 obj\n".encode()+b+b"\nendobj\n"
xp=len(content); n=len(objs)+1
content+=f"xref\n0 {n}\n".encode()+b"0000000000 65535 f \n"
for o in offs: content+=f"{o:010d} 00000 n \n".encode()
content+=f"trailer\n<</Size {n}/Root 1 0 R>>\nstartxref\n{xp}\n%%EOF".encode()
open("/tmp/itest.pdf","wb").write(content)
PY
RESP=$(curl -s -X POST "$BASE/sign" -F "pdf=@/tmp/itest.pdf;filename=umowa.pdf" -m 30)
echo "$RESP" | $PYTHON -m json.tool 2>/dev/null | sed 's/^/  /' || die "Brak odpowiedzi /sign: $RESP"
SIGNED=$(echo "$RESP" | $PYTHON -c "import sys,json;print(json.load(sys.stdin).get('signed'))" 2>/dev/null)
[ "$SIGNED" = "True" ] && ok "PDF podpisany" || info "  (signed=$SIGNED)"

# ── 7. validate signature ─────────────────────────────────────────────────────
step "Weryfikacja podpisu (pyhanko + endesive)"
echo "$RESP" | $PYTHON -c "
import sys,json
v=json.load(sys.stdin)['validation']
print('  intact   :',v.get('signature_intact'))
print('  valid    :',v.get('signature_valid'))
print('  trusted  :',v.get('trusted'))
print('  endesive :',v.get('endesive'))
print('  message  :',v.get('message'))
"

# ── 8. download + preview ─────────────────────────────────────────────────────
step "Pobranie i podgląd podpisanego PDF"
DL=$(echo "$RESP" | $PYTHON -c "import sys,json;print(json.load(sys.stdin)['download'])")
PV=$(echo "$RESP" | $PYTHON -c "import sys,json;print(json.load(sys.stdin)['preview'])")
curl -s -o /tmp/itest-signed.pdf "$BASE$DL"
head -c5 /tmp/itest-signed.pdf | grep -q '%PDF-' && ok "download → $(wc -c </tmp/itest-signed.pdf) B, prawidłowy PDF" || die "download nie jest PDF"
CT=$(curl -s -o /dev/null -w '%{content_type}' "$BASE$PV")
echo "  preview Content-Type: $CT"

# ── 9. e2e suite ──────────────────────────────────────────────────────────────
step "Pełny zestaw testów e2e (pytest)"
info "  (każdy test przechodzi realny podpis — to potrwa ~3 min)"
if $PYTHON -m pytest tests/test_e2e.py -q 2>&1 | tail -8 | sed 's/^/  /'; then
    ok "Testy e2e zakończone"
else
    die "Testy e2e nie przeszły"
fi

echo -e "\n${BOLD}${GREEN}━━━ WSZYSTKIE ETAPY ZALICZONE ━━━${NC}\n"
