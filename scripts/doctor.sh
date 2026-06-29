#!/bin/bash
# docker-esign doctor — diagnoza całego łańcucha e-Dowód: USB → pcscd → czytnik
# → karta → ATR → moduł PKCS#11 → eDOSign. Wskazuje, gdzie leży problem, więc
# nie mylisz warstwy USB/sterownika z warstwą certyfikatu czy aplikacji podpisu.
#
# Użycie:  make doctor   (lub)   bash scripts/doctor.sh
set -uo pipefail
cd "$(dirname "$0")/.."

IMAGE=docker-esign-ubuntu
VENDOR=0c4b; PRODUCT=0501
G='\033[0;32m'; R='\033[0;31m'; Y='\033[1;33m'; C='\033[0;36m'; B='\033[1m'; N='\033[0m'
ok(){ echo -e "${G}[✓]${N} $*"; }; bad(){ echo -e "${R}[✗]${N} $*"; }; warn(){ echo -e "${Y}[!]${N} $*"; }
hdr(){ echo -e "\n${B}${C}━━ $* ━━${N}"; }

FAIL_LAYER=""

# ── 1. HOST: warstwa USB (kernel) ─────────────────────────────────────────────
hdr "1. Host — czytnik na USB (lsusb)"
if command -v lsusb >/dev/null && lsusb | grep -qi "${VENDOR}:${PRODUCT}"; then
    ok "Czytnik widoczny na hoście: $(lsusb | grep -i ${VENDOR}:${PRODUCT} | sed 's/.*: //')"
else
    bad "Host nie widzi czytnika ${VENDOR}:${PRODUCT} w lsusb."
    echo "    → To warstwa USB/kernel, NIE Docker. Podłącz czytnik, sprawdź kabel/port."
    FAIL_LAYER="USB"
fi

# ── 2. Docker + obraz ─────────────────────────────────────────────────────────
hdr "2. Docker — obraz $IMAGE"
if ! command -v docker >/dev/null; then
    bad "Brak dockera w PATH."; echo; echo -e "${R}Diagnoza: zainstaluj Docker.${N}"; exit 1
fi
if docker image inspect "$IMAGE" >/dev/null 2>&1; then
    ok "Obraz zbudowany ($(docker images "$IMAGE" --format '{{.Size}}'))"
else
    bad "Brak obrazu — uruchom: make build"; FAIL_LAYER="${FAIL_LAYER:-IMAGE}"
fi

# Reszta diagnozy działa wewnątrz kontenera (własny pcscd — NIE host).
if [ "$FAIL_LAYER" = "USB" ] || [ "${FAIL_LAYER:-}" = "IMAGE" ]; then
    echo; echo -e "${R}${B}Diagnoza: napraw warstwę '${FAIL_LAYER}' przed dalszymi krokami.${N}"; exit 1
fi

hdr "3-6. Kontener — pcscd / czytnik / karta / moduł PKCS#11"
REPORT=$(docker run --rm --privileged --entrypoint="" \
    $([ -d /run/udev ] && echo "-v /run/udev:/run/udev:ro") \
    "$IMAGE" bash -c '
    rm -f /run/pcscd/pcscd.comm 2>/dev/null
    pcscd --foreground 2>/tmp/p.log & PCSCD_PID=$!
    sleep 3
    # 3. pcscd (use --foreground so the PID stays valid; plain pcscd daemonizes)
    if kill -0 "$PCSCD_PID" 2>/dev/null; then echo "PCSCD=ok"; else echo "PCSCD=fail"; fi
    # 4/5. czytnik + karta
    OUT=$(opensc-tool --list-readers 2>&1)
    if echo "$OUT" | grep -qE "^[0-9]+[[:space:]]+(Yes|No)"; then
        echo "READER=ok"
        LINE=$(echo "$OUT" | grep -E "^[0-9]+[[:space:]]+(Yes|No)" | head -1)
        echo "READERNAME=$(echo "$LINE" | sed -E "s/^[0-9]+[[:space:]]+(Yes|No)[[:space:]]+//")"
        [ "$(echo "$LINE" | awk "{print \$2}")" = "Yes" ] && echo "CARD=ok" || echo "CARD=absent"
        echo "ATR=$(opensc-tool --atr 2>/dev/null | grep -oE "[0-9a-fA-F]{2}(:[0-9a-fA-F]{2})+" | head -1)"
    elif grep -q "Open Port 0x200000 Failed" /tmp/p.log; then
        echo "READER=stuck"
    else
        echo "READER=none"
    fi
    # 6. moduł PKCS#11
    if [ -f /opt/edo-module/e-dowod-pkcs11-64.so ]; then
        INFO=$(pkcs11-tool --module /opt/edo-module/e-dowod-pkcs11-64.so --show-info 2>&1)
        if echo "$INFO" | grep -qi "e-dowod\|PWPW"; then echo "PKCS11=ok"; else echo "PKCS11=loadfail"; fi
    else
        echo "PKCS11=absent"
    fi
    # eDOSign
    [ -x /opt/edo-sign/bin/eDOSign ] && echo "EDOSIGN=ok" || echo "EDOSIGN=absent"
' 2>/dev/null)

get(){ echo "$REPORT" | grep "^$1=" | head -1 | cut -d= -f2-; }

# 3. pcscd
[ "$(get PCSCD)" = "ok" ] && ok "pcscd (w kontenerze) uruchomiony" || { bad "pcscd nie wystartował"; FAIL_LAYER=PCSCD; }

# 4. czytnik
case "$(get READER)" in
    ok)    ok "Czytnik zainicjalizowany: $(get READERNAME)";;
    stuck) bad "Czytnik w ZACIĘTYM stanie firmware (Open Port Failed) — odłącz i podłącz czytnik USB"; FAIL_LAYER=READER;;
    *)     bad "pcscd nie widzi czytnika (warstwa sterownika cyberjack/USB)"; FAIL_LAYER=READER;;
esac

# 5. karta
if [ "$(get READER)" = "ok" ]; then
    if [ "$(get CARD)" = "ok" ]; then ok "Karta w czytniku (ATR: $(get ATR))"
    else warn "Czytnik OK, ale brak karty — włóż e-Dowód do czytnika"; FAIL_LAYER="${FAIL_LAYER:-CARD}"; fi
fi

# 6. moduł PKCS#11
case "$(get PKCS11)" in
    ok)       ok "Moduł e-Dowód PKCS#11 ładuje się (PWPW)";;
    loadfail) bad "Moduł obecny, ale nie ładuje się poprawnie"; FAIL_LAYER="${FAIL_LAYER:-PKCS11}";;
    absent)   warn "Brak modułu e-Dowód — uruchom: make extract-module && make build";;
esac
[ "$(get EDOSIGN)" = "ok" ] && ok "eDOSign wbudowany (podpis kwalifikowany przez noVNC)" \
                            || warn "Brak eDOSign — dołóż gov/eDOSign-*.run i przebuduj"

# ── werdykt ───────────────────────────────────────────────────────────────────
hdr "Werdykt"
if [ -z "$FAIL_LAYER" ]; then
    if [ "$(get CARD)" = "ok" ]; then
        ok "Łańcuch sprawny — czytnik + karta + moduł gotowe."
        echo "    Podpis kwalifikowany:  make run-novnc  → http://localhost:6080/vnc.html (CAN + PIN)"
        echo "    Podpis programowy/test: make web        → http://localhost:5000"
    else
        warn "Sprzęt OK, brak karty — włóż e-Dowód i powtórz: make doctor"
    fi
else
    echo -e "${R}${B}Źródło problemu: warstwa ${FAIL_LAYER}.${N}"
    case "$FAIL_LAYER" in
        READER) echo "  cyberjack/pcscd w kontenerze. Najczęściej: przełącz czytnik USB (zacięty firmware).";;
        CARD)   echo "  Włóż kartę e-Dowód do czytnika.";;
        PKCS11) echo "  Moduł PKCS#11 — sprawdź make extract-module.";;
        PCSCD)  echo "  pcscd w kontenerze — zgłoś logi (docker logs).";;
    esac
fi
echo ""
