"""Shared signing / validation logic for docker-esign.

Used by both the web interface (app.py) and the CLI entrypoint.

Signing strategy (in order):
  1. PKCS#11 with a real card  — qualified signature from the smartcard.
     For the Polish e-Dowód this needs the official `e-dowod-pkcs11-64.so`
     middleware AND the card's CAN (via EDO_CAN) to establish PACEv2.
     OpenSC's stock `opensc-pkcs11.so` does NOT recognise the e-Dowód applet.
  2. Software certificate fallback — a REAL cryptographic PAdES signature
     using a locally-generated self-signed certificate. Not qualified, but
     fully valid/intact so the whole pipeline (sign → validate → preview)
     works end-to-end and can be verified.

Run as a CLI:  python3 signing.py <input.pdf> <output.pdf>
"""

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

# pyhanko logs a full traceback when a self-signed cert can't build a trust
# path — that's expected for our demo cert, so silence it (we report trusted=False).
logging.getLogger("pyhanko_certvalidator").setLevel(logging.CRITICAL)
logging.getLogger("pyhanko").setLevel(logging.CRITICAL)

import warnings
# endesive/cryptography emit DeprecationWarnings about non-positive serial numbers
# in older embedded certificates — irrelevant for our pipeline, suppress globally.
warnings.filterwarnings("ignore", category=DeprecationWarning)

# Path where the generated demo signing certificate is cached (PKCS#12).
DEMO_CERT_PATH = Path(os.environ.get("DEMO_CERT_PATH", "/tmp/docker-esign-demo-signer.p12"))
DEMO_CERT_PASSWORD = b"docker-esign"

# Default PKCS#11 module. Prefer the official e-Dowód module (bundled from the
# e-dowód menedżer installer) when present, else fall back to OpenSC.
# Override explicitly with the PKCS11_MODULE env var.
EDO_PKCS11 = "/opt/edo-module/e-dowod-pkcs11-64.so"
OPENSC_PKCS11 = "/usr/lib/x86_64-linux-gnu/opensc-pkcs11.so"
DEFAULT_PKCS11 = os.environ.get(
    "PKCS11_MODULE",
    EDO_PKCS11 if Path(EDO_PKCS11).exists() else OPENSC_PKCS11,
)


# ---------------------------------------------------------------------------
# Reader / card detection
# ---------------------------------------------------------------------------

def check_reader() -> dict:
    """Return reader/card status via opensc-tool --list-readers.

    opensc-tool output format:
        # Detected readers (pcsc)
        Nr.  Card  Features  Name
        0    Yes   PIN pad   REINER SCT cyberJack ...
    """
    base = {"connected": False, "card_present": False, "reader_name": "", "atr": "", "output": ""}
    try:
        r = subprocess.run(
            ["opensc-tool", "--list-readers"],
            capture_output=True, text=True, timeout=5,
        )
        output = (r.stdout + r.stderr).strip()
        base["output"] = output[:600]

        reader_line = None
        for line in output.splitlines():
            if re.match(r"^\s*\d+\s+(Yes|No)\b", line):
                reader_line = line
                break

        if reader_line is None:
            return base

        base["connected"] = True
        # Name = everything after the 3 fixed columns; split on 2+ spaces.
        base["reader_name"] = re.split(r"\s{2,}", reader_line.strip())[-1]
        base["card_present"] = reader_line.split()[1] == "Yes"

        if base["card_present"]:
            atr = subprocess.run(
                ["opensc-tool", "--atr"],
                capture_output=True, text=True, timeout=5,
            )
            m = re.search(r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2})+)", atr.stdout)
            if m:
                base["atr"] = m.group(1)
        return base
    except subprocess.TimeoutExpired:
        base["output"] = "Timeout opensc-tool"
        return base
    except Exception as e:
        base["output"] = str(e)
        return base


# ---------------------------------------------------------------------------
# Signing — PKCS#11 (real smartcard)
# ---------------------------------------------------------------------------

# C_SetCAN / PACE return codes (reverse-engineered: CKR_PACE_* string table is
# indexed from base 0x52; 0x54 = CARD_NOT_PRESENT confirmed empirically).
EDO_PACE_CODES = {
    0x00: "OK",
    0x53: "BŁĘDNY CAN — wpisz 6 cyfr z awersu karty",
    0x54: "BRAK KARTY w czytniku (albo czytnik zacięty — przełącz USB)",
    0x55: "kartę wyjęto w trakcie",
    0x56: "brak czytnika",
    0x57: "timeout czytnika",
    0x58: "czytnik odłączony",
    0x59: "operacja anulowana",
    0x5A: "inny błąd PACE",
}


def _edo_set_can(module: str, can: str) -> tuple[bool, str]:
    """Establish PACEv2 on the official e-Dowód module via its vendor C_SetCAN.

    The module exposes no slots until the CAN is set. We load it via ctypes,
    initialise, enumerate readers (required — calling C_SetCAN first segfaults),
    then call C_SetCAN. Because pyhanko loads the SAME .so in this process, the
    PACE state persists and its slots then become visible. Returns (ok, msg)
    with a SPECIFIC reason on failure.
    """
    import ctypes
    CK_RV = ctypes.c_ulong
    try:
        lib = ctypes.CDLL(module)
    except OSError as e:
        return False, f"nie można załadować modułu: {e}"
    for fn, argt in (("C_Initialize", [ctypes.c_void_p]),
                     ("C_GetSlotList", [ctypes.c_ubyte, ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_ulong)]),
                     ("C_SetCAN", [ctypes.c_char_p])):
        getattr(lib, fn).restype = CK_RV
        getattr(lib, fn).argtypes = argt
    rv = lib.C_Initialize(None)
    if rv not in (0, 0x191):  # 0x191 = ALREADY_INITIALIZED
        return False, f"C_Initialize rv=0x{rv:08X}"
    n = ctypes.c_ulong(0)
    lib.C_GetSlotList(0, None, ctypes.byref(n))  # enumerate readers first
    if n.value == 0:
        return False, "moduł nie widzi czytnika (pcscd/cyberjack)"
    rv = lib.C_SetCAN(can.encode())
    if rv != 0:
        reason = EDO_PACE_CODES.get(rv, f"kod 0x{rv:08X}")
        return False, reason
    return True, "PACE OK"


def sign_pkcs11(in_path: Path, out_path: Path, pin: str = "",
                module: str = None, can: str = None) -> tuple[bool, str]:
    """Sign via a PKCS#11 module (real card).

    For the official e-Dowód module, the CAN is injected via the vendor
    C_SetCAN function (PACEv2) before pyhanko opens its session — the module
    then exposes the signature token. The PIN is entered on the reader's secure
    PIN pad (cyberJack komfort) or passed as user_pin. Returns (ok, message).
    """
    module = module or DEFAULT_PKCS11
    can = can or os.environ.get("EDO_CAN", "")

    if not Path(module).exists():
        return False, f"Brak biblioteki PKCS#11: {module}"

    # For the official e-Dowód module, set the CAN (PACE) first so slots appear.
    if "e-dowod-pkcs11" in module:
        if not can:
            return False, ("Moduł e-Dowód wymaga CAN (6 cyfr z awersu karty). "
                           "Podaj CAN w formularzu / EDO_CAN=...")
        ok, msg = _edo_set_can(module, can)
        if not ok:
            return False, f"e-Dowód PACE: {msg}"

    try:
        from pyhanko.config.pkcs11 import PKCS11SignatureConfig
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import signers
        from pyhanko.sign.pkcs11 import PKCS11SigningContext

        cfg = PKCS11SignatureConfig(module_path=module, slot_no=0)
        with PKCS11SigningContext(config=cfg, user_pin=pin or None) as signer:
            with open(in_path, "rb") as inf, open(out_path, "wb") as outf:
                w = IncrementalPdfFileWriter(inf)
                meta = signers.PdfSignatureMetadata(field_name="Sig1")
                signers.sign_pdf(w, meta, signer=signer, output=outf)
        return True, "Podpisano kwalifikowanym certyfikatem z karty"
    except ImportError:
        return False, "pyhanko/python-pkcs11 niedostępne"
    except Exception as e:
        msg = str(e)
        is_edo = "e-dowod-pkcs11" in module
        no_slot = any(s in msg.lower() for s in
                      ("no slot", "token not present", "slot", "tokennotpresent"))
        if is_edo and no_slot:
            # The official module exposes no slots until the CAN is set via its
            # vendor C_SetCAN call (done by the eDOSign GUI / e-dowod_can helper).
            return False, (
                "Oficjalny moduł e-Dowód załadowany, ale brak slotu — karta wymaga "
                "ustawienia CAN przez PACE (funkcja C_SetCAN). Standardowe pyhanko "
                "tego nie woła. Użyj eDOSign przez noVNC (make run-novnc) do podpisu "
                "kwalifikowanego CAN+PIN."
            )
        if "TokenNotRecognised" in msg or "token not recognized" in msg.lower():
            return False, (
                "Karta nie rozpoznana przez ten moduł PKCS#11 (opensc nie zna e-Dowodu). "
                "Zbuduj obraz z gov/e-dowod-*.run, aby dołączyć oficjalny moduł."
            )
        # Distinguish PIN-phase failures (standard PKCS#11 CKR codes / pyhanko text).
        ml = msg.lower()
        if "pinincorrect" in ml.replace("_", "") or "pin_incorrect" in ml or "incorrect pin" in ml:
            return False, "BŁĘDNY PIN (PIN2 podpisu osobistego) — wpisz poprawny PIN."
        if "pinlocked" in ml.replace("_", "") or "pin_locked" in ml:
            return False, "PIN ZABLOKOWANY — odblokuj kartę PUK-iem w e-dowód menedżer."
        if "pinexpired" in ml.replace("_", "") or "pin_expired" in ml:
            return False, "PIN WYGASŁ — ustaw nowy PIN w e-dowód menedżer."
        if "incompletecertificateinfo" in ml or "no certificate" in ml or "cert" in ml and "found" in ml:
            return False, ("Brak certyfikatu PODPISU OSOBISTEGO na karcie — "
                           "certyfikat może być nieaktywny (sprawa do urzędu, nie PIN).")
        return False, f"Błąd PKCS#11: {msg}"


# ---------------------------------------------------------------------------
# Signing — software certificate fallback (real signature, self-signed)
# ---------------------------------------------------------------------------

def _ensure_demo_cert():
    """Generate (once) and load a demo self-signed signer. Returns a SimpleSigner."""
    from datetime import datetime, timezone, timedelta
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from asn1crypto import x509 as asn1x509, keys as asn1keys
    from pyhanko.sign import signers

    if DEMO_CERT_PATH.exists():
        data = DEMO_CERT_PATH.read_bytes()
        key, cert, _ = pkcs12.load_key_and_certificates(data, DEMO_CERT_PASSWORD)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subj = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, u"docker-esign demo signer (NIEKWALIFIKOWANY)"),
            x509.NameAttribute(NameOID.COUNTRY_NAME, u"PL"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, u"docker-esign"),
        ])
        now = datetime.now(timezone.utc)
        ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
        cert = (
            x509.CertificateBuilder()
            .subject_name(subj).issuer_name(subj).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            # Standards-compliant extensions (endesive's chain check needs AKI/SKI)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=True, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.ObjectIdentifier("1.3.6.1.5.5.7.3.4")]), critical=False)
            .add_extension(ski, critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski),
                critical=False)
            .sign(key, hashes.SHA256())
        )
        p12 = pkcs12.serialize_key_and_certificates(
            b"docker-esign", key, cert, None,
            serialization.BestAvailableEncryption(DEMO_CERT_PASSWORD),
        )
        try:
            DEMO_CERT_PATH.write_bytes(p12)
        except OSError:
            pass  # non-fatal if /tmp not writable

    return signers.SimpleSigner(
        signing_cert=asn1x509.Certificate.load(
            cert.public_bytes(serialization.Encoding.DER)),
        signing_key=asn1keys.PrivateKeyInfo.load(
            key.private_bytes(serialization.Encoding.DER,
                              serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())),
        cert_registry=None,
    )


def sign_software(in_path: Path, out_path: Path) -> tuple[bool, str]:
    """Produce a REAL PAdES signature using a generated self-signed cert."""
    try:
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import signers

        signer = _ensure_demo_cert()
        with open(in_path, "rb") as inf, open(out_path, "wb") as outf:
            w = IncrementalPdfFileWriter(inf)
            meta = signers.PdfSignatureMetadata(field_name="Sig1")
            signers.sign_pdf(w, meta, signer=signer, output=outf)
        return True, "Podpisano certyfikatem programowym (self-signed, niekwalifikowany)"
    except Exception as e:
        # Last resort: plain copy so the user still gets an output file.
        try:
            import shutil
            shutil.copy2(in_path, out_path)
        except Exception:
            pass
        return False, f"Podpis programowy nieudany: {e}"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _endesive_crosscheck(path: Path) -> dict | None:
    """Independent second-opinion validation via endesive.

    Returns {hash_ok, signature_ok, cert_ok} for the first signature, or None
    if endesive is unavailable / can't parse. Used to corroborate pyhanko —
    if both libraries agree the signature is intact, confidence is higher.
    """
    try:
        from endesive import pdf as endesive_pdf
    except ImportError:
        return None
    try:
        import contextlib, io
        # endesive prints "***** failed certificate verification" and related
        # messages to stdout and emits DeprecationWarnings — suppress both so
        # they don't pollute our structured output.
        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), \
             warnings.catch_warnings():
            warnings.simplefilter("ignore")
            results = endesive_pdf.verify(path.read_bytes())
        if not results:
            return None
        hash_ok, sig_ok, cert_ok = results[0]
        return {"hash_ok": bool(hash_ok), "signature_ok": bool(sig_ok),
                "cert_ok": bool(cert_ok), "signatures": len(results)}
    except Exception:
        return None


def validate_pdf(path: Path) -> dict:
    """Validate PDF structure and any embedded signature (pyhanko + endesive)."""
    base = {"valid_pdf": False, "signatures_found": 0,
            "signature_valid": None, "signature_intact": None,
            "trusted": None, "signer": "", "endesive": None, "message": ""}
    try:
        data = path.read_bytes()
    except Exception as e:
        return {**base, "message": str(e)}

    if not data.startswith(b"%PDF-"):
        return {**base, "message": "Nieprawidłowy plik (brak nagłówka %PDF-)"}
    if b"%%EOF" not in data:
        return {**base, "message": "Uszkodzony PDF (brak %%EOF)"}

    base["valid_pdf"] = True
    base["signatures_found"] = len(re.findall(rb"/ByteRange\s*\[", data))

    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature

        # Keep the file open for the whole validation — pyhanko reads lazily.
        with open(path, "rb") as f:
            sigs = list(PdfFileReader(f).embedded_signatures)
            base["signatures_found"] = len(sigs)
            if not sigs:
                return {**base, "message": "Brak podpisu kryptograficznego"}

            st = validate_pdf_signature(sigs[0])
            base["signature_intact"] = bool(st.intact)
            base["signature_valid"] = bool(st.intact and st.valid)
            base["trusted"] = bool(st.trusted)
            try:
                base["signer"] = sigs[0].signer_cert.subject.human_friendly
            except Exception:
                base["signer"] = ""

        # Independent corroboration via endesive (defense in depth).
        base["endesive"] = _endesive_crosscheck(path)

        verdict = "PRAWIDŁOWY" if base["signature_valid"] else "NIEPRAWIDŁOWY"
        trust = "zaufany (kwalifikowany)" if base["trusted"] else "niezaufany (self-signed/demo)"
        cc = ""
        if base["endesive"]:
            agree = base["endesive"]["hash_ok"] == bool(base["signature_intact"])
            cc = f", endesive: {'potwierdza' if agree else 'ROZBIEŻNOŚĆ'}"
        base["message"] = (
            f"Podpis {verdict} — integralność: "
            f"{'OK' if base['signature_intact'] else 'NARUSZONA'}, certyfikat: {trust}{cc}"
        )
        return base
    except ImportError:
        n = base["signatures_found"]
        return {**base, "message": (
            f"Znaleziono {n} podpis(ów) (brak pyhanko do weryfikacji)" if n
            else "Brak podpisu kryptograficznego")}
    except Exception as e:
        if "xref" in str(e).lower():
            return {**base, "message": "Uproszczony PDF — weryfikacja podpisu pominięta"}
        return {**base, "message": f"Walidacja: {e}"}


# ---------------------------------------------------------------------------
# Orchestrator — full process returning the 4-step structure
# ---------------------------------------------------------------------------

def process(in_path, out_path, *, pin="", allow_software_fallback=True,
            pkcs11_module=None, edo_can=None) -> dict:
    """Run the full reader → card → sign → validate flow.

    Returns a dict with: signed (bool), method, steps[], validation, device.
    """
    in_path, out_path = Path(in_path), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    device = check_reader()

    signed = False
    method = "none"
    sign_msg = ""

    if device["connected"] and device["card_present"]:
        signed, sign_msg = sign_pkcs11(in_path, out_path, pin=pin,
                                       module=pkcs11_module, can=edo_can)
        if signed:
            method = "pkcs11"

    if not signed and allow_software_fallback:
        sw_ok, sw_msg = sign_software(in_path, out_path)
        if sw_ok:
            signed_note = sign_msg + " → " if sign_msg else ""
            sign_msg = f"{signed_note}{sw_msg}"
            method = "software"
        else:
            sign_msg = sw_msg
            method = "copy"
    elif not signed:
        import shutil
        shutil.copy2(in_path, out_path)
        method = "copy"

    validation = validate_pdf(out_path)

    steps = [
        {"step": "device", "label": "Czytnik kart", "ok": device["connected"],
         "message": device["reader_name"] or ("Czytnik wykryty" if device["connected"]
                                               else "Brak czytnika kart")},
        {"step": "card", "label": "Karta e-Dowód", "ok": device["card_present"],
         "message": (f"Karta wykryta (ATR: {device['atr']})" if device["card_present"]
                     else "Karta nieobecna — włóż kartę do czytnika")},
        {"step": "sign", "label": "Podpisywanie", "ok": method in ("pkcs11", "software"),
         "message": sign_msg or "Nie podpisano"},
        {"step": "validate", "label": "Weryfikacja podpisu",
         "ok": validation["valid_pdf"] and (validation["signature_valid"] is not False),
         "message": validation["message"]},
    ]

    return {
        "signed": method in ("pkcs11", "software"),
        "qualified": method == "pkcs11",
        "method": method,
        "steps": steps,
        "validation": validation,
        "device": device,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli():
    if len(sys.argv) < 3:
        print("usage: signing.py <input.pdf> <output.pdf> [pin]", file=sys.stderr)
        sys.exit(2)
    in_path, out_path = sys.argv[1], sys.argv[2]
    pin = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("SIGN_PIN", "")

    result = process(in_path, out_path, pin=pin)

    G, R, Y, N = "\033[0;32m", "\033[0;31m", "\033[1;33m", "\033[0m"
    icons = {True: f"{G}[✓]{N}", False: f"{R}[✗]{N}"}
    titles = {"device": "Krok 1/4 — Sprawdzanie czytnika kart",
              "card": "Krok 2/4 — Sprawdzanie karty e-Dowód",
              "sign": "Krok 3/4 — Podpisywanie PDF",
              "validate": "Krok 4/4 — Weryfikacja podpisu"}
    for s in result["steps"]:
        warn = s["step"] == "validate" and not result["qualified"]
        icon = f"{Y}[!]{N}" if (warn and s["ok"]) else icons[s["ok"]]
        print(f"\n{Y}▶ {titles[s['step']]}{N}")
        print(f"{icon} {s['message']}")

    print("\n" + "═" * 44)
    if result["qualified"]:
        print(f"{G}[✓]{N} Podpis KWALIFIKOWANY z karty e-Dowód")
    elif result["signed"]:
        print(f"{Y}[!]{N} Podpis NIEKWALIFIKOWANY (certyfikat programowy)")
        print("    Do podpisu kwalifikowanego e-Dowód potrzebne:")
        print("    • oficjalne eDOSign / e-dowod-pkcs11-64.so (gov.pl)")
        print("    • PKCS11_MODULE=<.so> i EDO_CAN=<6-cyfrowy CAN z karty>")
    else:
        print(f"{R}[✗]{N} Nie udało się podpisać — zapisano kopię")
    print(f"    Plik: {out_path}")
    print("═" * 44 + "\n")

    sys.exit(0 if result["signed"] else 1)


if __name__ == "__main__":
    _cli()
