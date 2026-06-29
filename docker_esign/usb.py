"""USB device detection for smartcard readers."""

import subprocess
import re
from typing import Optional, Tuple
from .config import EsignConfig


def find_usb_device(vendor_id: str, product_id: str) -> Optional[Tuple[str, str]]:
    """
    Returns (bus, device) tuple if found, None otherwise.
    Parses `lsusb` output: Bus 001 Device 004: ID 0c4b:0501 ...
    """
    try:
        result = subprocess.run(["lsusb"], capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None

    pattern = re.compile(
        rf"Bus (\d+) Device (\d+): ID {re.escape(vendor_id)}:{re.escape(product_id)}",
        re.IGNORECASE,
    )
    match = pattern.search(result.stdout)
    if match:
        return match.group(1), match.group(2)
    return None


def get_device_path(bus: str, device: str) -> str:
    return f"/dev/bus/usb/{bus.zfill(3)}/{device.zfill(3)}"


def resolve_usb_device(config: EsignConfig) -> Optional[str]:
    """
    Returns the /dev/bus/usb/... path for the configured reader,
    or None if not found.
    """
    if config.usb_bus and config.usb_device:
        return get_device_path(config.usb_bus, config.usb_device)

    found = find_usb_device(config.usb_vendor_id, config.usb_product_id)
    if found:
        bus, device = found
        config.usb_bus = bus
        config.usb_device = device
        return get_device_path(bus, device)

    return None
