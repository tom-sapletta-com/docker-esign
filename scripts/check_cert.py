#!/usr/bin/env python3
"""Headless e-Dowód certificate probe (no GUI / no VNC).

Loads the official e-dowod-pkcs11-64.so, sets the CAN via the vendor C_SetCAN
function (PACEv2), then lists the card's certificate objects — answering: is an
ACTIVE personal-signature certificate present? If none appears, the problem is
the certificate, not the PIN.

Each step is printed (flushed) BEFORE the native call, so if the module
segfaults the last printed line tells you exactly where it died.

Usage:  python3 -u scripts/check_cert.py <CAN>
        make check-cert CAN=123456
"""
import ctypes
import os
import subprocess
import sys

MODULE = os.environ.get("PKCS11_MODULE", "/opt/edo-module/e-dowod-pkcs11-64.so")

# Standard PKCS#11 CKR codes that the module's exported API actually returns.
# IMPORTANT: the module does NOT let you drive PACE via the exported C_SetCAN /
# C_EstablishSecureConnection — both return 0x54 (CKR_FUNCTION_NOT_SUPPORTED),
# even after C_OpenSession. The CAN is injected by the official e-dowod_can
# helper through a QSharedMemory channel, not through these calls. So for the
# CAN/PIN flow you must use the eDOSign app (make run-novnc). The reliable
# HEADLESS signals are the PC/SC reader/card state (ATR) checked below.
CKR = {
    0x00: "CKR_OK",
    0x54: "CKR_FUNCTION_NOT_SUPPORTED (moduł nie steruje PACE przez ten call)",
    0xE0: "CKR_TOKEN_NOT_PRESENT",
    0xE1: "CKR_TOKEN_NOT_RECOGNIZED",
    0x101: "CKR_PIN_INCORRECT",
    0x102: "CKR_PIN_INVALID",
    0x103: "CKR_PIN_LEN_RANGE",
    0x104: "CKR_PIN_EXPIRED",
    0x105: "CKR_PIN_LOCKED",
}


def ckr_msg(rv):
    return f"{CKR.get(rv, 'kod')} (0x{rv:08X})"


def pcsc_card_state():
    """Independent card presence via PC/SC (ATR visible before PACE).
    Returns 'card' / 'no-card' / 'no-reader'."""
    try:
        out = subprocess.run(["opensc-tool", "--list-readers"],
                             capture_output=True, text=True, timeout=5)
        txt = out.stdout + out.stderr
        for line in txt.splitlines():
            parts = line.split()
            if parts and parts[0].isdigit():
                return "card" if parts[1] == "Yes" else "no-card"
        return "no-reader"
    except Exception:
        return "no-reader"
CK_RV = ctypes.c_ulong
CKF_SERIAL_SESSION = 0x00000004
CKO_CERTIFICATE = 0x00000001
CKA_CLASS = 0x00000000
CKA_LABEL = 0x00000003


class CK_ATTRIBUTE(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong),
                ("pValue", ctypes.c_void_p),
                ("ulValueLen", ctypes.c_ulong)]


def log(msg):
    print(msg, flush=True)


def step(msg):
    print(f"  → {msg} ...", end=" ", flush=True)


def done(msg=""):
    print(f"OK {msg}".rstrip(), flush=True)


def main():
    if len(sys.argv) < 2:
        log("usage: check_cert.py <CAN>")
        return 2
    can = sys.argv[1].encode()
    log(f"[i] Moduł: {MODULE}")

    step("ładowanie modułu (ctypes)")
    try:
        lib = ctypes.CDLL(MODULE)
    except OSError as e:
        log(f"FAIL: {e}")
        return 1
    done()

    for fn, restype, argt in (
        ("C_Initialize",   CK_RV, [ctypes.c_void_p]),
        ("C_GetSlotList",  CK_RV, [ctypes.c_ubyte, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]),
        ("C_SetCAN",       CK_RV, [ctypes.c_char_p]),
        ("C_OpenSession",  CK_RV, [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]),
        ("C_FindObjectsInit", CK_RV, [ctypes.c_ulong, ctypes.POINTER(CK_ATTRIBUTE), ctypes.c_ulong]),
        ("C_FindObjects",  CK_RV, [ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]),
        ("C_FindObjectsFinal", CK_RV, [ctypes.c_ulong]),
        ("C_GetAttributeValue", CK_RV, [ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(CK_ATTRIBUTE), ctypes.c_ulong]),
    ):
        try:
            f = getattr(lib, fn); f.restype = restype; f.argtypes = argt
        except AttributeError:
            log(f"[!] moduł nie eksportuje {fn}")

    step("C_Initialize")
    rv = lib.C_Initialize(None)
    if rv not in (0, 0x191):
        log(f"FAIL rv=0x{rv:08X}"); return 1
    done()

    step("C_GetSlotList (enumeracja czytników)")
    n = ctypes.c_ulong(0)
    lib.C_GetSlotList(0, None, ctypes.byref(n))
    done(f"czytniki={n.value}")
    if n.value == 0:
        log("[✗] Moduł nie widzi czytnika — przełącz czytnik USB / make doctor")
        return 1

    # ── Authoritative, reliable signal: PC/SC reader+card state (ATR) ──────────
    # This is what we CAN determine headlessly and distinctly.
    card = pcsc_card_state()
    log("")
    if card == "no-reader":
        log("[✗] BRAK CZYTNIKA — pcscd nie widzi czytnika (przełącz USB / make doctor).")
        return 1
    if card == "no-card":
        log("[✗] BRAK KARTY — czytnik jest, ale nie ma w nim karty. Włóż e-Dowód.")
        return 1
    log("[✓] CZYTNIK + KARTA obecne (PC/SC widzi ATR karty).")

    # ── PACE attempt via the exported API (does NOT work — documents why) ──────
    step(f"C_SetCAN (PACE, CAN={can.decode()})")
    rv = lib.C_SetCAN(can)
    print(f"→ {ckr_msg(rv)}", flush=True)
    if rv == 0x54:
        log("")
        log("[!] Moduł NIE pozwala ustawić CAN przez bezpośrednie wywołanie API")
        log("    (C_SetCAN/C_EstablishSecureConnection → CKR_FUNCTION_NOT_SUPPORTED).")
        log("    Oficjalny CAN/PIN flow idzie przez aplikację eDOSign (QSharedMemory).")
        log("")
        log("    → Podpis kwalifikowany: make run-novnc  → http://localhost:6080")
        log("      (tam wpiszesz CAN, a PIN na PIN-padzie czytnika).")
        log("")
        log("    Headlessowo potwierdzono natomiast: czytnik OK, karta OK, moduł")
        log("    ładuje się (PWPW). Brak okna PIN2 NIE wynika więc z czytnika/karty.")
        return 2
    if rv != 0:
        log(f"[✗] PACE nieudane: {ckr_msg(rv)}")
        return 1
    log("[✓] PACE OK — kanał z kartą nawiązany")

    step("C_GetSlotList (token_present)")
    nt = ctypes.c_ulong(0)
    lib.C_GetSlotList(1, None, ctypes.byref(nt))
    done(f"sloty_z_tokenem={nt.value}")
    if nt.value == 0:
        log("[✗] Brak tokenu mimo PACE — certyfikat może być nieaktywny.")
        return 1
    slots = (ctypes.c_ulong * nt.value)()
    lib.C_GetSlotList(1, slots, ctypes.byref(nt))

    total = 0
    for i in range(nt.value):
        slot = slots[i]
        step(f"C_OpenSession slot {slot}")
        sess = ctypes.c_ulong(0)
        rv = lib.C_OpenSession(slot, CKF_SERIAL_SESSION, None, None, ctypes.byref(sess))
        if rv != 0:
            log(f"rv=0x{rv:08X} (pomijam)"); continue
        done()

        cls = ctypes.c_ulong(CKO_CERTIFICATE)
        tmpl = (CK_ATTRIBUTE * 1)()
        tmpl[0].type = CKA_CLASS
        tmpl[0].pValue = ctypes.cast(ctypes.pointer(cls), ctypes.c_void_p)
        tmpl[0].ulValueLen = ctypes.sizeof(cls)
        step(f"FindObjects (certyfikaty) slot {slot}")
        lib.C_FindObjectsInit(sess, tmpl, 1)
        handles = (ctypes.c_ulong * 32)()
        found = ctypes.c_ulong(0)
        lib.C_FindObjects(sess, handles, 32, ctypes.byref(found))
        lib.C_FindObjectsFinal(sess)
        done(f"znaleziono={found.value}")

        for h in range(found.value):
            la = (CK_ATTRIBUTE * 1)()
            la[0].type = CKA_LABEL
            la[0].pValue = None
            la[0].ulValueLen = 0
            lib.C_GetAttributeValue(sess, handles[h], la, 1)
            label = ""
            ln = la[0].ulValueLen
            if 0 < ln < 4096:
                buf = ctypes.create_string_buffer(ln)
                la[0].pValue = ctypes.cast(buf, ctypes.c_void_p)
                lib.C_GetAttributeValue(sess, handles[h], la, 1)
                label = buf.raw[:ln].decode("utf-8", "replace")
            log(f"      • {label or '(bez etykiety)'}")
        total += found.value

    log("")
    if total:
        log(f"[✓] Znaleziono {total} certyfikat(ów). Jeśli jest wśród nich")
        log("    certyfikat PODPISU OSOBISTEGO → podpis poprosi o PIN2.")
    else:
        log("[✗] Brak certyfikatów — certyfikat podpisu osobistego najpewniej")
        log("    NIE jest aktywny na e-Dowodzie (to nie błąd PIN-u).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
