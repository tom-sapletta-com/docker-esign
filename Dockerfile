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


FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    pcscd pcsc-tools libpcsclite1 libccid opensc \
    libusb-1.0-0 usbutils \
    python3 python3-flask python3-pip python3-cryptography \
    && pip3 install --no-cache-dir 'pyhanko[opentype]' python-pkcs11 \
    && rm -rf /root/.cache/pip /var/lib/apt/lists/*

# Copy compiled pcsc-cyberjack IFD handler from builder
COPY --from=builder /install/usr/lib/pcsc /usr/lib/pcsc
COPY --from=builder /install/usr/etc/cyberjack.conf.default /usr/etc/cyberjack.conf.default

# udev rules for REINER SCT cyberJack RFID comfort (0c4b:0501)
RUN mkdir -p /etc/udev/rules.d && \
    echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="0c4b", ATTRS{idProduct}=="0501", MODE="0666", GROUP="plugdev"' \
    > /etc/udev/rules.d/93-cyberjack.rules

RUN ldconfig

WORKDIR /pdfs
RUN mkdir -p /pdfs/input /pdfs/output

COPY webapp/ /webapp/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5000

ENTRYPOINT ["/entrypoint.sh"]
