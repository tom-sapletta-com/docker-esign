#!/bin/bash
# Extract the official e-Dowód PKCS#11 module (e-dowod-pkcs11-64.so) and its
# PACE/CAN helper from the e-dowód menedżer installer into gov/edo-module/.
#
# The Qt Installer Framework binary crashes when stdin is /dev/null (so it can't
# run in a Docker build). We run it in a throwaway Ubuntu container WITH a real
# stdin, and grab the component files the instant they are extracted (the
# installer rolls them back on a post-install step).
#
# Usage:  make extract-module    (or)    bash scripts/extract-edo-module.sh
set -euo pipefail
cd "$(dirname "$0")/.."

RUN=$(ls gov/e-dowod-*.run 2>/dev/null | head -1 || true)
if [ -z "$RUN" ]; then
    echo "✗ Brak gov/e-dowod-*.run — pobierz 'e-dowód menedżer' z gov.pl do katalogu gov/"
    exit 1
fi
echo "▶ Wyodrębniam moduł PKCS#11 z: $RUN"

OUT="$(pwd)/gov/edo-module"
mkdir -p "$OUT"

docker run --rm -v "$(pwd)/gov:/gov:ro" -v "$OUT:/out" ubuntu:22.04 bash -c '
set -e
export DEBIAN_FRONTEND=noninteractive QT_QPA_PLATFORM=minimal
apt-get update -qq >/dev/null 2>&1
apt-get install -y -qq \
  libfontconfig1 libfreetype6 libgl1 libxkbcommon0 libxkbcommon-x11-0 libdbus-1-3 \
  libx11-6 libxrender1 libxext6 libxcb1 libxcb-render0 libxcb-shm0 libxcb-icccm4 \
  libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 \
  libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxcb-util1 libxi6 \
  libsm6 libice6 >/dev/null 2>&1
cp /gov/e-dowod-*.run /tmp/m.run && chmod +x /tmp/m.run
# Grabber: copy the module the moment it appears, before the installer rolls back.
( for i in $(seq 1 3000); do
    if [ -f /opt/edo-manager/e-dowod-pkcs11-64.so ]; then
      for f in e-dowod-pkcs11-64.so e-dowod_can libssl.so.3 libcrypto.so.3; do
        cp -af "/opt/edo-manager/$f" /out/ 2>/dev/null || true
      done
      break
    fi
    sleep 0.02
  done ) &
GRAB=$!
# Foreground installer WITH a stdin (the container stdin) so Qt does not abort.
/tmp/m.run in --root /opt/edo-manager --accept-licenses --default-answer --confirm-command >/dev/null 2>&1 || true
kill $GRAB 2>/dev/null || true
[ -f /out/e-dowod-pkcs11-64.so ]
' < /dev/tty 2>/dev/null || \
docker run --rm -i -v "$(pwd)/gov:/gov:ro" -v "$OUT:/out" ubuntu:22.04 bash -c '
set -e
export DEBIAN_FRONTEND=noninteractive QT_QPA_PLATFORM=minimal
apt-get update -qq >/dev/null 2>&1
apt-get install -y -qq \
  libfontconfig1 libfreetype6 libgl1 libxkbcommon0 libxkbcommon-x11-0 libdbus-1-3 \
  libx11-6 libxrender1 libxext6 libxcb1 libxcb-render0 libxcb-shm0 libxcb-icccm4 \
  libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 \
  libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxcb-util1 libxi6 \
  libsm6 libice6 >/dev/null 2>&1
cp /gov/e-dowod-*.run /tmp/m.run && chmod +x /tmp/m.run
( for i in $(seq 1 3000); do
    if [ -f /opt/edo-manager/e-dowod-pkcs11-64.so ]; then
      for f in e-dowod-pkcs11-64.so e-dowod_can libssl.so.3 libcrypto.so.3; do
        cp -af "/opt/edo-manager/$f" /out/ 2>/dev/null || true
      done; break
    fi; sleep 0.02
  done ) & GRAB=$!
yes "" | /tmp/m.run in --root /opt/edo-manager --accept-licenses --default-answer --confirm-command >/dev/null 2>&1 || true
kill $GRAB 2>/dev/null || true
[ -f /out/e-dowod-pkcs11-64.so ]
'

if [ -f "$OUT/e-dowod-pkcs11-64.so" ]; then
    chmod +x "$OUT/e-dowod_can" 2>/dev/null || true
    echo "✓ Moduł wyodrębniony do gov/edo-module/:"
    ls -la "$OUT"
    echo "  → przebuduj obraz: make build"
else
    echo "✗ Nie udało się wyodrębnić modułu"
    exit 1
fi
