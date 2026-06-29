#!/bin/bash
# Entrypoint for docker-esign container.
# Modes:
#   ENABLE_WEB=1          → Flask web interface on :5000
#   <filename> argument   → CLI: check reader → sign → validate (signing.py)
#   (no args)             → pcscd daemon only (for testing)

set -euo pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[✓]${NC} $*"; }
fail() { echo -e "${RED}[✗]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
step() { echo -e "\n${YELLOW}▶ $*${NC}"; }

# ── pcscd ─────────────────────────────────────────────────────────────────────
step "Uruchamianie pcscd (PC/SC daemon)"
# NOTE: We intentionally skip USBDEVFS_RESET — testing showed it causes
# "Open Port 0x200000 Failed" in the cyberjack IFD handler. Without it,
# pcscd initialises the reader cleanly.
# Remove a stale comm socket left over from a previous run (docker restart),
# otherwise pcscd refuses to start ("Another pcscd seems to be running").
rm -f /run/pcscd/pcscd.comm /run/pcscd/pcscd.pid 2>/dev/null || true
pcscd --foreground 2>/tmp/pcscd.log &
PCSCD_PID=$!
sleep 3

if kill -0 "$PCSCD_PID" 2>/dev/null; then
    ok "pcscd uruchomiony (PID $PCSCD_PID)"
else
    fail "pcscd nie uruchomił się"; grep -i "error\|fail" /tmp/pcscd.log | tail -5; exit 1
fi

# ── reader health check ───────────────────────────────────────────────────────
# The cyberjack firmware can get stuck after a previous session ("Open Port
# 0x200000 Failed"): the reader is still enumerated on USB but pcscd cannot open
# it, and only a physical unplug/replug recovers it. Detect and guide the user.
check_reader_health() {
    if opensc-tool --list-readers 2>/dev/null | grep -qE "^[0-9]+[[:space:]]+(Yes|No)"; then
        ok "Czytnik zainicjalizowany przez pcscd"
        return 0
    fi
    if grep -q "Open Port 0x200000 Failed" /tmp/pcscd.log 2>/dev/null; then
        fail "Czytnik jest na USB, ale w ZACIĘTYM stanie firmware (Open Port Failed)."
        warn "  → Odłącz i podłącz ponownie czytnik cyberJack, potem uruchom kontener jeszcze raz."
        warn "    (pcscd ma hotplug — po przełączeniu wykryje czytnik bez restartu)"
    else
        warn "Brak zainicjalizowanego czytnika — podłącz czytnik z kartą e-Dowód."
    fi
    return 1
}
check_reader_health || true

# ── PodpisGOV mode (podpis.gov.pl) ───────────────────────────────────────────
# Runs the official PodpisGOV NexU-style local signing server on :8640 (HTTPS,
# REST API). Its PIN / certificate dialogs are JavaFX, so we also start a
# virtual display + noVNC (:6080) to interact with them. The browser flow is:
# open podpis.gov.pl, which talks to https://localhost:8640 (forward this port).
if [ "${ENABLE_PODPISGOV:-0}" = "1" ]; then
    export DISPLAY=:0 HOME=/root
    SCREEN="${NOVNC_GEOMETRY:-1280x800x24}"
    step "Tryb PodpisGOV (podpis.gov.pl) + noVNC"
    mkdir -p /root/.pksigner
    Xvfb :0 -screen 0 "$SCREEN" -ac +extension RANDR >/tmp/xvfb.log 2>&1 &
    sleep 2
    fluxbox >/tmp/fluxbox.log 2>&1 &
    sleep 1
    x11vnc -display :0 -nopw -forever -shared -quiet -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
    sleep 1
    websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/websockify.log 2>&1 &
    ok "noVNC (dialogi PIN): http://localhost:6080/vnc.html"

    if [ -x /opt/PodpisGOV/PodpisGOV ]; then
        ok "Uruchamiam PodpisGOV (REST/HTTPS na :8640)…"
        # dbus session — dorkbox SystemTray needs it, otherwise tray init can hang.
        mkdir -p /run/dbus && dbus-daemon --system --fork 2>/dev/null || true
        # -Djava.security.egd=urandom MUST be a real JVM arg (not JAVA_TOOL_OPTIONS,
        # which the BELSOFT JRE doesn't always honour) — otherwise the first-run SSL
        # keystore generation blocks on /dev/random and Spring Boot never starts.
        # The launcher appends PodpisGOV.l4j.ini options BEFORE -jar, so write it there.
        grep -q 'egd' /opt/PodpisGOV/PodpisGOV.l4j.ini 2>/dev/null || \
            echo "-Djava.security.egd=file:/dev/./urandom" >> /opt/PodpisGOV/PodpisGOV.l4j.ini
        # PodpisGOV binds 127.0.0.1:8640 only (NexU design); if 8640 is taken it
        # falls back to 8641 — so socat must NOT use 8640/8641. It re-exposes
        # 127.0.0.1:8640 on 0.0.0.0:9640 for Docker port-forward (host 8640 → 9640).
        socat TCP-LISTEN:9640,fork,reuseaddr,bind=0.0.0.0 TCP:127.0.0.1:8640 \
            >/tmp/socat.log 2>&1 &
        ok "socat: host :8640 → PodpisGOV :8640 (otwórz podpis.gov.pl w przeglądarce)"
        cd /opt/PodpisGOV
        while true; do
            ./PodpisGOV >>/tmp/podpisgov.log 2>&1 || {
                warn "PodpisGOV zakończył się — ostatnie logi:"
                grep -iE "started|error|exception|8640" /tmp/podpisgov.log | tail -8 | sed 's/^/  /'
                warn "Restart za 3s…"
            }
            sleep 3
        done
    else
        fail "Brak /opt/PodpisGOV — pobierz z podpis.gov.pl do gov/podpisgovpl/"
        wait "$PCSCD_PID"
    fi
    exit 0
fi

# ── noVNC + eDOSign GUI mode ─────────────────────────────────────────────────
# Runs the official PWPW eDOSign app on a virtual display, streamed to the
# browser via noVNC. The smartcard is reachable through the pcscd started above,
# so the user signs with a qualified e-Dowód certificate (CAN + PIN) in the UI.
if [ "${ENABLE_NOVNC:-0}" = "1" ]; then
    export DISPLAY=:0
    SCREEN="${NOVNC_GEOMETRY:-1280x800x24}"
    step "Tryb noVNC + eDOSign"
    Xvfb :0 -screen 0 "$SCREEN" -ac +extension RANDR >/tmp/xvfb.log 2>&1 &
    sleep 2
    fluxbox >/tmp/fluxbox.log 2>&1 &
    sleep 1
    x11vnc -display :0 -nopw -forever -shared -quiet -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
    sleep 1
    # noVNC web bridge → http://localhost:6080/vnc.html
    websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/websockify.log 2>&1 &
    ok "noVNC: http://localhost:6080/vnc.html  (eDOSign uruchamia się na pulpicie)"

    # Upload service — wgraj PDF z przeglądarki do /pdfs/input/ podczas gdy
    # eDOSign działa w sesji VNC. Port 5000.
    python3 /webapp/upload.py >/tmp/upload.log 2>&1 &
    ok "Upload: http://localhost:5000  (wgraj PDF → otwórz w eDOSign)"

    if [ -x /opt/edo-sign/bin/eDOSign ]; then
        ok "Uruchamiam eDOSign…"
        # eDOSign (jpackage/JavaFX) writes user data and a single-instance lock
        # to $HOME/eDOSign/. The lock survives container restarts and crashes,
        # so remove it before every start to avoid "nie można zablokować pliku".
        mkdir -p "$HOME/eDOSign"
        cd /opt/edo-sign
        while true; do
            rm -f "$HOME/eDOSign"/*.lock "$HOME/eDOSign"/.lock 2>/dev/null || true
            # Also kill any zombie Java processes that might hold the lock via socket
            pkill -f 'eDOSign' 2>/dev/null || true
            sleep 1
            ./bin/eDOSign >>/tmp/edosign.log 2>&1 || {
                warn "eDOSign zakończył się — ostatnie logi:"
                tail -10 /tmp/edosign.log | sed 's/^/  /'
                warn "Restart za 3s…"
            }
            sleep 3
        done
    else
        fail "Brak /opt/edo-sign — zbuduj obraz z plikami gov/ (eDOSign-*.run)"
        wait "$PCSCD_PID"
    fi
    exit 0
fi

# ── web mode ─────────────────────────────────────────────────────────────────
if [ "${ENABLE_WEB:-0}" = "1" ]; then
    ok "Tryb web — Flask na :5000"
    exec python3 /webapp/app.py
fi

# ── CLI signing mode ──────────────────────────────────────────────────────────
if [ -z "${1:-}" ]; then
    echo ""
    warn "Nie podano pliku do podpisania ani trybu pracy. Dostępne opcje:"
    echo "    • docker-esign run --file <plik.pdf>   — podpisz PDF (pdfs/input → pdfs/output)"
    echo "    • docker-esign run --novnc             — oficjalny eDOSign w przeglądarce (:6080)"
    echo "    • ENABLE_WEB=1                          — webowy upload→podpis→download (:5000)"
    echo ""
    warn "Czekam na zdarzenia pcscd (hotplug). Ctrl-C aby zakończyć."
    wait "$PCSCD_PID"
    exit 0
fi

INPUT_FILE="$1"
INPUT_PATH="/pdfs/input/${INPUT_FILE}"
OUTPUT_PATH="/pdfs/output/${INPUT_FILE%.pdf}_signed.pdf"

echo ""
echo "════════════════════════════════════════════"
echo " docker-esign — podpisywanie PDF"
echo " Plik: $INPUT_FILE"
echo "════════════════════════════════════════════"

if [ ! -f "$INPUT_PATH" ]; then
    fail "Plik nie znaleziony: $INPUT_PATH"
    echo "  Upewnij się że plik jest w katalogu pdfs/input/"
    kill "$PCSCD_PID" 2>/dev/null || true
    exit 1
fi

# All reader-check / sign / validate logic lives in the shared Python module.
# EDO_CAN / SIGN_PIN / PKCS11_MODULE env vars are read by signing.py.
# Don't let set -e abort on demo-mode exit code 1 — capture it instead.
RC=0
python3 /webapp/signing.py "$INPUT_PATH" "$OUTPUT_PATH" || RC=$?

kill "$PCSCD_PID" 2>/dev/null || true
exit $RC
