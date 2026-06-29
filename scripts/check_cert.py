#!/usr/bin/env python3
"""Headless e-Dowód certificate probe (no GUI / no VNC).

Loads the official e-dowod-pkcs11-64.so, sets the CAN via the vendor C_SetCAN
function (establishes PACEv2), then lists the slots/tokens and certificate
objects on the card. This answers the key question: does the card expose an
ACTIVE personal-signature certificate? If no signature certificate appears,
the problem is the certificate (not yet active / not readable), not the PIN.

Usage:  python3 scripts/check_cert.py <CAN>
        make check-cert CAN=123456

Run inside the container (needs pcscd + the reader). The Makefile target does
this for you.
"""
import ctypes
import sys

MODULE = "/opt/edo-module/e-dowod-pkcs11-64.so"
CK_RV = ctypes.c_ulong
CKF_SERIAL_SESSION = 0x00000004
CKO_CERTIFICATE = 0x00000001
CKA_CLASS = 0x00000000
CKA_LABEL = 0x00000003
CKA_CERTIFICATE_TYPE = 0x00000080


class CK_ATTRIBUTE(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong),
                ("pValue", ctypes.c_void_p),
                ("ulValueLen", ctypes.c_ulong)]


def rvname(rv):
    names = {0x00: "OK", 0x54: "PACE_CARD_NOT_PRESENT?",
             0xE0: "TOKEN_NOT_PRESENT", 0xA0: "?"}
    return names.get(rv, f"0x{rv:08X}")


def main():
    if len(sys.argv) < 2:
        print("usage: check_cert.py <CAN>", file=sys.stderr)
        return 2
    can = sys.argv[1].encode()

    try:
        lib = ctypes.CDLL(MODULE)
    except OSError as e:
        print(f"[✗] Nie można załadować modułu {MODULE}: {e}")
        return 1

    lib.C_Initialize.restype = CK_RV
    lib.C_Initialize.argtypes = [ctypes.c_void_p]
    rv = lib.C_Initialize(None)
    print(f"[i] C_Initialize: {rvname(rv)}")
    if rv not in (0, 0x191):  # 0x191 = CKR_CRYPTOKI_ALREADY_INITIALIZED
        print("[✗] Inicjalizacja nieudana")
        return 1

    # The module must enumerate readers/slots before C_SetCAN — calling
    # C_SetCAN immediately after C_Initialize segfaults (uninitialised reader
    # context). C_GetSlotList(0, ...) establishes it.
    lib.C_GetSlotList.restype = CK_RV
    lib.C_GetSlotList.argtypes = [ctypes.c_ubyte, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    pre = ctypes.c_ulong(0)
    lib.C_GetSlotList(0, None, ctypes.byref(pre))  # all slots (incl. empty reader)
    print(f"[i] Czytniki widoczne dla modułu: {pre.value}")
    if pre.value == 0:
        print("[✗] Moduł nie widzi czytnika — pcscd/cyberjack (uruchom: make doctor).")
        return 1

    lib.C_SetCAN.restype = CK_RV
    lib.C_SetCAN.argtypes = [ctypes.c_char_p]
    rv = lib.C_SetCAN(can)
    print(f"[i] C_SetCAN(CAN): {rvname(rv)}")
    if rv != 0:
        print("[✗] PACE nie powiódł się — sprawdź CAN (6 cyfr z awersu karty) "
              "oraz czy karta jest w czytniku.")
        return 1
    print("[✓] PACE OK — kanał z kartą nawiązany")

    # Slots with a token present
    lib.C_GetSlotList.restype = CK_RV
    lib.C_GetSlotList.argtypes = [ctypes.c_ubyte, ctypes.c_void_p,
                                  ctypes.POINTER(ctypes.c_ulong)]
    n = ctypes.c_ulong(0)
    lib.C_GetSlotList(1, None, ctypes.byref(n))
    print(f"[i] Sloty z tokenem: {n.value}")
    if n.value == 0:
        print("[✗] Brak tokenów mimo PACE — certyfikat może być nieaktywny.")
        return 1
    slots = (ctypes.c_ulong * n.value)()
    lib.C_GetSlotList(1, slots, ctypes.byref(n))

    lib.C_OpenSession.restype = CK_RV
    lib.C_OpenSession.argtypes = [ctypes.c_ulong, ctypes.c_ulong,
                                  ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.POINTER(ctypes.c_ulong)]
    lib.C_FindObjectsInit.restype = CK_RV
    lib.C_FindObjectsInit.argtypes = [ctypes.c_ulong, ctypes.POINTER(CK_ATTRIBUTE), ctypes.c_ulong]
    lib.C_FindObjects.restype = CK_RV
    lib.C_FindObjects.argtypes = [ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                  ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
    lib.C_FindObjectsFinal.restype = CK_RV
    lib.C_FindObjectsFinal.argtypes = [ctypes.c_ulong]
    lib.C_GetAttributeValue.restype = CK_RV
    lib.C_GetAttributeValue.argtypes = [ctypes.c_ulong, ctypes.c_ulong,
                                        ctypes.POINTER(CK_ATTRIBUTE), ctypes.c_ulong]

    total_certs = 0
    for si in range(n.value):
        slot = slots[si]
        sess = ctypes.c_ulong(0)
        rv = lib.C_OpenSession(slot, CKF_SERIAL_SESSION, None, None, ctypes.byref(sess))
        if rv != 0:
            print(f"  [!] slot {slot}: C_OpenSession {rvname(rv)}")
            continue

        cls = ctypes.c_ulong(CKO_CERTIFICATE)
        tmpl = (CK_ATTRIBUTE * 1)()
        tmpl[0].type = CKA_CLASS
        tmpl[0].pValue = ctypes.cast(ctypes.byref(cls), ctypes.c_void_p)
        tmpl[0].ulValueLen = ctypes.sizeof(cls)
        lib.C_FindObjectsInit(sess, tmpl, 1)

        handles = (ctypes.c_ulong * 16)()
        found = ctypes.c_ulong(0)
        lib.C_FindObjects(sess, handles, 16, ctypes.byref(found))
        lib.C_FindObjectsFinal(sess)

        print(f"  slot {slot}: {found.value} certyfikat(ów)")
        for hi in range(found.value):
            h = handles[hi]
            # read label length
            la = (CK_ATTRIBUTE * 1)()
            la[0].type = CKA_LABEL
            la[0].pValue = None
            la[0].ulValueLen = 0
            lib.C_GetAttributeValue(sess, h, la, 1)
            label = ""
            if la[0].ulValueLen and la[0].ulValueLen != ctypes.c_ulong(-1).value:
                buf = ctypes.create_string_buffer(la[0].ulValueLen)
                la[0].pValue = ctypes.cast(buf, ctypes.c_void_p)
                lib.C_GetAttributeValue(sess, h, la, 1)
                label = buf.raw[:la[0].ulValueLen].decode("utf-8", "replace")
            print(f"      • {label or '(bez etykiety)'}")
        total_certs += found.value

    print()
    if total_certs:
        print(f"[✓] Znaleziono {total_certs} certyfikat(ów) na karcie.")
        print("    Jeśli jest wśród nich certyfikat PODPISU OSOBISTEGO →")
        print("    warstwa certyfikatu działa, podpis poprosi o PIN2.")
    else:
        print("[✗] Brak certyfikatów — najpewniej certyfikat podpisu osobistego "
              "nie jest AKTYWNY na e-Dowodzie (to nie błąd PIN-u).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
