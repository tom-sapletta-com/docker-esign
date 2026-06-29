"""Configuration for docker-esign."""

from dataclasses import dataclass, field
from typing import Optional


REINER_SCT_VENDOR_ID = "0c4b"
REINER_SCT_PRODUCT_ID = "0501"

DOCKER_IMAGE_NAME = "docker-esign-ubuntu"
DOCKER_CONTAINER_NAME = "esign-runner"

NOVNC_PORT = 6080
VNC_PORT = 5900


@dataclass
class EsignConfig:
    image_name: str = DOCKER_IMAGE_NAME
    container_name: str = DOCKER_CONTAINER_NAME
    usb_vendor_id: str = REINER_SCT_VENDOR_ID
    usb_product_id: str = REINER_SCT_PRODUCT_ID
    enable_novnc: bool = False
    novnc_port: int = NOVNC_PORT
    vnc_port: int = VNC_PORT
    privileged: bool = True   # required for cyberjack card access via libudev
    pdf_input_dir: str = "./pdfs/input"
    pdf_output_dir: str = "./pdfs/output"
    extra_docker_args: list = field(default_factory=list)
    usb_bus: Optional[str] = None
    usb_device: Optional[str] = None
