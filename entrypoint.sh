#!/bin/bash
# Entrypoint for docker-esign container.
# Modes:
#   ENABLE_WEB=1          → Flask web interface on :5000
#   <filename> argument   → CLI: check reader → sign → validate
#   (no args)             → pcscd daemon only (for testing)

set -euo pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[✓]${NC} $*"; }
fail() { echo -e "${RED}[✗]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
step() { echo -e "\n${YELLOW}▶ $*${NC}"; }

# ── pcscd ─────────────────────────────────────────────────────────────────────
step "Uruchamianie pcscd (PC/SC daemon)"
# NOTE: We intentionally skip USBDEVFS_RESET here.
# Testing showed that the USB reset causes "Open Port 0x200000 Failed"
# in the cyberjack IFD handler. Without it, pcscd initialises the reader cleanly.
pcscd --foreground 2>/tmp/pcscd.log &
PCSCD_PID=$!
sleep 3

if kill -0 "$PCSCD_PID" 2>/dev/null; then
    ok "pcscd uruchomiony (PID $PCSCD_PID)"
else
    fail "pcscd nie uruchomił się"; grep -i "error\|fail" /tmp/pcscd.log | tail -5; exit 1
fi

# ── web mode ─────────────────────────────────────────────────────────────────
if [ "${ENABLE_WEB:-0}" = "1" ]; then
    ok "Tryb web — Flask na :5000"
    exec python3 /webapp/app.py
fi

# ── CLI signing mode ──────────────────────────────────────────────────────────
if [ -z "${1:-}" ]; then
    warn "Brak pliku do podpisania. Oczekuję na pcscd…"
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

# ── Krok 1: czytnik ──────────────────────────────────────────────────────────
step "Krok 1/4 — Sprawdzanie czytnika kart"
READER_OUTPUT=$(opensc-tool --list-readers 2>&1 || true)

# opensc-tool format: "Nr.  Card  Features  Name"
# Card column: "Yes" (card present), "No" (empty slot)
READER_LINE=$(echo "$READER_OUTPUT" | grep -E "^[0-9]+\s+(Yes|No)" || true)

if [ -z "$READER_LINE" ]; then
    fail "Brak czytnika kart"
    echo "  Upewnij się że czytnik jest podłączony do USB"
    echo "  i że kontener ma dostęp do /dev/bus/usb/"
    READER_OK=0
    CARD_OK=0
else
    # Split on 2+ spaces to get the Name column (last field after Nr/Card/Features)
    READER_NAME=$(echo "$READER_LINE" | awk -F'  +' '{print $NF}' | xargs)
    ok "Czytnik: $READER_NAME"
    READER_OK=1

    # ── Krok 2: karta ────────────────────────────────────────────────────────
    step "Krok 2/4 — Sprawdzanie karty e-Dowód"
    CARD_COL=$(echo "$READER_LINE" | awk '{print $2}')
    if [ "$CARD_COL" = "Yes" ]; then
        ATR=$(opensc-tool --reader 0 --atr 2>&1 || true)
        ok "Karta wykryta w czytniku"
        [ -n "$ATR" ] && echo "  ATR: $ATR"
        CARD_OK=1
    else
        fail "Karta nieobecna w czytniku"
        warn "Włóż kartę e-Dowód do czytnika i uruchom ponownie"
        CARD_OK=0
    fi
fi

# ── Krok 3: podpisywanie ─────────────────────────────────────────────────────
step "Krok 3/4 — Podpisywanie PDF"

mkdir -p "$(dirname "$OUTPUT_PATH")"

if [ ! -f "$INPUT_PATH" ]; then
    fail "Plik nie znaleziony: $INPUT_PATH"
    echo "  Upewnij się że plik jest w katalogu pdfs/input/"
    kill "$PCSCD_PID" 2>/dev/null || true
    exit 1
fi

SIGNED=0

if [ "$READER_OK" -eq 1 ] && [ "$CARD_OK" -eq 1 ]; then
    echo "  Próba podpisania przez PKCS#11 (opensc-pkcs11.so)…"
    SIGN_RESULT=$(python3 - "$INPUT_PATH" "$OUTPUT_PATH" "${SIGN_PIN:-}" <<'PYEOF' 2>&1
import sys
from pathlib import Path

in_path  = Path(sys.argv[1])
out_path = Path(sys.argv[2])
pin      = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None
OPENSC_PKCS11 = "/usr/lib/x86_64-linux-gnu/opensc-pkcs11.so"

try:
    from pyhanko.config.pkcs11 import PKCS11SignatureConfig
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko.sign.pkcs11 import PKCS11SigningContext

    cfg = PKCS11SignatureConfig(module_path=OPENSC_PKCS11, slot_no=0)
    with PKCS11SigningContext(config=cfg, user_pin=pin or None) as signer:
        with open(in_path, "rb") as inf, open(out_path, "wb") as outf:
            w = IncrementalPdfFileWriter(inf)
            meta = signers.PdfSignatureMetadata(field_name="Sig1")
            signers.sign_pdf(w, meta, signer=signer, output=outf)
    print("OK")
except Exception as e:
    print(f"FAIL:{e}")
PYEOF
    )
    if [ "$SIGN_RESULT" = "OK" ]; then
        ok "Podpisano certyfikatem z karty e-Dowód"
        SIGNED=1
    else
        REASON=$(echo "$SIGN_RESULT" | sed 's/^FAIL://')
        warn "PKCS#11 nie powiodło się: $REASON"
        warn "Przełączam na tryb demo (kopia)"
    fi
fi

if [ "$SIGNED" -eq 0 ]; then
    cp "$INPUT_PATH" "$OUTPUT_PATH"
    if   [ "$READER_OK" -eq 0 ]; then warn "Tryb demo — brak czytnika"
    elif [ "$CARD_OK"   -eq 0 ]; then warn "Tryb demo — brak karty"
    else                               warn "Tryb demo — PKCS#11 nieudany (patrz wyżej)"
    fi
fi

# ── Krok 4: walidacja ────────────────────────────────────────────────────────
step "Krok 4/4 — Walidacja podpisanego pliku"

python3 - "$OUTPUT_PATH" "$SIGNED" <<'PYEOF'
import sys
from pathlib import Path

out_path   = Path(sys.argv[1])
was_signed = sys.argv[2] == "1"
data       = out_path.read_bytes()

if not data.startswith(b"%PDF-"):
    print("  [✗] Nieprawidłowy plik wyjściowy (brak nagłówka %PDF-)")
    sys.exit(1)

if b"%%EOF" not in data:
    print("  [✗] Uszkodzony PDF (brak %%EOF)")
    sys.exit(1)

print(f"  [✓] Struktura PDF prawidłowa ({len(data):,} bajtów)")

try:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature

    with open(out_path, "rb") as f:
        sigs = list(PdfFileReader(f).embedded_signatures)

    if sigs:
        s = validate_pdf_signature(sigs[0])
        valid = s.intact and s.valid
        icon = "✓" if valid else "✗"
        print(f"  [{icon}] Podpis: {'PRAWIDŁOWY' if valid else 'NIEPRAWIDŁOWY'}")
        print(f"       Integralność:  {'OK' if s.intact else 'NARUSZONA'}")
        print(f"       Certyfikat:    {'zaufany' if s.trusted else 'niezaufany'}")
    else:
        if was_signed:
            print("  [✗] Brak osadzonego podpisu (błąd procesu podpisywania)")
        else:
            print("  [!] Brak podpisu kryptograficznego (tryb demo)")
            print("       → Włóż kartę e-Dowód i uruchom ponownie")
except ImportError:
    print("  [!] pyhanko niedostępne — pominięto weryfikację podpisu")
except Exception as e:
    # pyhanko can't parse malformed xref in test PDFs — not a real signing error
    if "xref" in str(e).lower():
        print("  [!] Weryfikacja podpisu: uproszczony PDF (brak pełnych tabel xref)")
    else:
        print(f"  [!] Weryfikacja: {e}")

print(f"\n  Plik: {out_path}")
PYEOF

echo ""
echo "════════════════════════════════════════════"
if [ "$SIGNED" -eq 1 ]; then
    ok "Gotowe — PDF podpisany certyfikatem z karty e-Dowód"
else
    warn "Gotowe — TRYB DEMO (kopia bez podpisu kryptograficznego)"
fi
echo "  Wyjście: $OUTPUT_PATH"
echo "════════════════════════════════════════════"
echo ""

kill "$PCSCD_PID" 2>/dev/null || true
