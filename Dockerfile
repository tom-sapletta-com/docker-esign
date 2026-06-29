# ─────────────────────────────────────────────────────────────────────────────
# Stage 1 — build the pcsc-cyberjack IFD handler from source
# ─────────────────────────────────────────────────────────────────────────────
FROM ubuntu:22.04 AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    git ca-certificates \
    g++ make autoconf automake libtool pkg-config \
    libpcsclite-dev libusb-1.0-0-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --depth=1 https://github.com/nunojpg/pcsc-cyberjack /build/pcsc-cyberjack

WORKDIR /build/pcsc-cyberjack
# -Wno-narrowing: upstream uses NTSTATUS 0xC... casts to int in switch-cases (C++11 strict)
RUN autoreconf -i && \
    ./configure --prefix=/usr CXXFLAGS='-Wno-narrowing' && \
    make -j"$(nproc)" && \
    make install DESTDIR=/install


# ─────────────────────────────────────────────────────────────────────────────
# Stage 2 — install the official eDOSign app headlessly to /opt/edo-sign
# The Qt Installer Framework binary needs an X-less Qt platform plugin and the
# xcb runtime libs just to RUN; it then extracts the app to the default root.
# The post-install desktop-file copy succeeds because we install to /opt as root.
# ─────────────────────────────────────────────────────────────────────────────
FROM ubuntu:22.04 AS edosign

ENV DEBIAN_FRONTEND=noninteractive QT_QPA_PLATFORM=minimal

RUN apt-get update && apt-get install -y --no-install-recommends \
    libfontconfig1 libfreetype6 libgl1 libxkbcommon0 libxkbcommon-x11-0 libdbus-1-3 \
    libx11-6 libxrender1 libxext6 libxcb1 libxcb-render0 libxcb-shm0 \
    libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
    libxcb-shape0 libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxcb-util1 \
    libxi6 libsm6 libice6 \
    && rm -rf /var/lib/apt/lists/*

# Copy the whole gov/ dir (always present via gov/README.md) so the build works
# even when the large *.run installers are absent — eDOSign is then skipped.
COPY gov/ /govsrc/
RUN mkdir -p /usr/share/applications /opt/edo-sign && \
    run=$(ls /govsrc/eDOSign-*.run 2>/dev/null | head -1); \
    if [ -n "$run" ]; then \
        echo "Installing eDOSign from $run"; \
        chmod +x "$run"; \
        "$run" in --accept-licenses --default-answer --confirm-command || true; \
        test -x /opt/edo-sign/bin/eDOSign || { echo "ERROR: eDOSign extraction failed"; exit 1; }; \
    else \
        echo "No gov/eDOSign-*.run present — building WITHOUT the eDOSign GUI."; \
    fi


# NOTE on the e-Dowód PKCS#11 module:
# The official module (e-dowod-pkcs11-64.so) comes from the e-dowód menedżer
# installer. That Qt installer crashes when stdin is /dev/null (as in a Docker
# build), so it cannot be run at build time. Instead, extract it once on the
# host with `make extract-module` (scripts/extract-edo-module.sh) into
# gov/edo-module/, which the runtime stage COPYs below.


# ─────────────────────────────────────────────────────────────────────────────
# Stage 3 — runtime
# ─────────────────────────────────────────────────────────────────────────────
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    pcscd pcsc-tools libpcsclite1 libccid opensc \
    libusb-1.0-0 usbutils \
    python3 python3-flask python3-pip python3-cryptography \
    # noVNC stack: virtual display + VNC + browser bridge + minimal WM + file manager
    xvfb x11vnc novnc websockify fluxbox net-tools xterm pcmanfm socat \
    # eDOSign (Java/JavaFX GTK) GUI runtime libraries
    libgtk-3-0 libxtst6 libxss1 libnss3 libxrender1 libxext6 libx11-6 \
    libgl1 libfontconfig1 libfreetype6 libxi6 libxrandr2 libxcursor1 \
    libxdamage1 libxcomposite1 libasound2 libcups2 libpango-1.0-0 \
    libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 libatk1.0-0 libatk-bridge2.0-0 \
    libxkbcommon0 libdbus-1-3 ca-certificates \
    # PodpisGOV (JavaFX + dorkbox SystemTray) extra deps: AppIndicator tray +
    # GTK sound module + dbus, otherwise it errors on tray init.
    libcanberra-gtk-module libappindicator1 libayatana-appindicator3-1 \
    libgtk2.0-0 dbus-x11 libxslt1.1 libxxf86vm1 \
    && pip3 install --no-cache-dir 'pyhanko[opentype]' python-pkcs11 \
    # endesive --no-deps: we use only pdf.verify (cryptography+asn1crypto already
    # present); its pykcs11 dep needs a C toolchain we don't want in runtime.
    && pip3 install --no-cache-dir --no-deps endesive \
    && rm -rf /root/.cache/pip /var/lib/apt/lists/*

# Compiled pcsc-cyberjack IFD handler
COPY --from=builder /install/usr/lib/pcsc /usr/lib/pcsc
COPY --from=builder /install/usr/etc/cyberjack.conf.default /usr/etc/cyberjack.conf.default

# Official eDOSign qualified-signing app
COPY --from=edosign /opt/edo-sign /opt/edo-sign

# PodpisGOV (podpis.gov.pl) — NexU-style local HTTPS signing server on :8640
# with a REST API. Self-contained (bundled JRE). Pre-downloaded into
# gov/podpisgovpl/ (.gitkeep keeps the dir; contents gitignored, 285 MB).
COPY gov/podpisgovpl/ /opt/PodpisGOV/
RUN if [ -f /opt/PodpisGOV/PodpisGOV ]; then \
        chmod +x /opt/PodpisGOV/PodpisGOV; echo "PodpisGOV bundled."; \
    else echo "No PodpisGOV (pobierz z podpis.gov.pl do gov/podpisgovpl/)."; fi

# Official e-Dowód PKCS#11 module, pre-extracted on the host into gov/edo-module/
# (see scripts/extract-edo-module.sh). The dir always exists (.gitkeep) so this
# COPY never fails; it contains the module only when it has been extracted.
COPY gov/edo-module/ /opt/edo-module/
# Do NOT add /opt/edo-module to the global ld path — the bundled libcrypto.so.3
# would shadow the system one and break other tools (EVP_ripemd160). The module
# itself only needs libpcsclite (present); if it dlopens the bundled openssl it
# finds it via its own directory. Just make the CAN helper executable.
RUN if [ -f /opt/edo-module/e-dowod-pkcs11-64.so ]; then \
        chmod +x /opt/edo-module/e-dowod_can 2>/dev/null || true; \
        # RPATH=$ORIGIN: the module finds its bundled libcrypto/libssl in its own \
        # dir at runtime, without polluting the global ld path (scoped, safe). \
        apt-get update && apt-get install -y --no-install-recommends patchelf \
          && patchelf --set-rpath '$ORIGIN' /opt/edo-module/e-dowod-pkcs11-64.so \
          && apt-get purge -y patchelf && apt-get autoremove -y \
          && rm -rf /var/lib/apt/lists/*; \
        echo "e-Dowód PKCS#11 module bundled (RPATH=\$ORIGIN)."; \
    else \
        echo "No e-Dowód PKCS#11 module (run 'make extract-module' to add it)."; \
    fi

# udev rules for REINER SCT cyberJack RFID comfort (0c4b:0501)
RUN mkdir -p /etc/udev/rules.d && \
    echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="0c4b", ATTRS{idProduct}=="0501", MODE="0666", GROUP="plugdev"' \
    > /etc/udev/rules.d/93-cyberjack.rules

RUN ldconfig

# Fluxbox right-click desktop menu with file manager and terminal
RUN mkdir -p /root/.fluxbox && printf '%s\n' \
    '[begin] (Menu)' \
    '  [exec] (Menedżer plików — /pdfs) {pcmanfm /pdfs}' \
    '  [exec] (Terminal) {xterm}' \
    '  [separator]' \
    '  [restart] (Restart WM) {}' \
    '[end]' \
    > /root/.fluxbox/menu

WORKDIR /pdfs
RUN mkdir -p /pdfs/input /pdfs/output

COPY webapp/ /webapp/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# 5000 = web upload UI, 6080 = noVNC (eDOSign GUI)
EXPOSE 5000 6080 9640

ENTRYPOINT ["/entrypoint.sh"]
