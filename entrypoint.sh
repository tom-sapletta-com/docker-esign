#!/bin/bash
set -e

# Reset the REINER SCT reader before starting pcscd.
# The cyberjack firmware gets stuck after a previous pcscd session ends;
# USBDEVFS_RESET forces a USB-level reset so the next pcscd can init it.
USB_RESET_PY=$(cat <<'PYEOF'
import fcntl, glob, sys, os

USBDEVFS_RESET = 0x5514
VENDOR  = "0c4b"
PRODUCT = "0501"

for devdir in glob.glob("/sys/bus/usb/devices/*"):
    try:
        vid = open(f"{devdir}/idVendor").read().strip()
        pid = open(f"{devdir}/idProduct").read().strip()
        devpath = open(f"{devdir}/devpath").read().strip()
        busnum  = open(f"{devdir}/busnum").read().strip()
        devnum  = open(f"{devdir}/devnum").read().strip()
    except OSError:
        continue
    if vid == VENDOR and pid == PRODUCT:
        node = f"/dev/bus/usb/{int(busnum):03d}/{int(devnum):03d}"
        print(f"[usbreset] {node} ({vid}:{pid})", flush=True)
        try:
            with open(node, "wb") as f:
                fcntl.ioctl(f, USBDEVFS_RESET, 0)
            print("[usbreset] OK", flush=True)
        except Exception as e:
            print(f"[usbreset] WARNING: {e}", flush=True)
        sys.exit(0)

print(f"[usbreset] Reader {VENDOR}:{PRODUCT} not found", flush=True)
PYEOF
)

python3 -c "$USB_RESET_PY" 2>&1 || true
sleep 5

echo "[entrypoint] Starting pcscd..."
pcscd --foreground --debug &
PCSCD_PID=$!

sleep 2

echo "[entrypoint] pcscd started (PID $PCSCD_PID)"

if [ "${ENABLE_WEB:-0}" = "1" ]; then
    echo "[entrypoint] Starting web interface on :5000"
    exec python3 /webapp/app.py
elif [ -n "$1" ]; then
    echo "[entrypoint] Signing PDF: $1"
    # replace with actual signing command, e.g.:
    # sign-pdf /pdfs/input/"$1" /pdfs/output/"$1"
    echo "[entrypoint] (demo) sign-pdf /pdfs/input/$1 /pdfs/output/$1"
else
    echo "[entrypoint] No file specified. Waiting for pcscd..."
    wait $PCSCD_PID
fi
