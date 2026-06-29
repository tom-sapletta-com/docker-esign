"""Docker runner for the e-signing container."""

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .config import EsignConfig
from .usb import resolve_usb_device


class DockerEsignRunner:
    def __init__(self, config: Optional[EsignConfig] = None):
        self.config = config or EsignConfig()

    def build_image(self, dockerfile_path: Optional[str] = None) -> bool:
        """Build the Docker image from the project Dockerfile."""
        if dockerfile_path is None:
            dockerfile_path = str(Path(__file__).parent.parent / "Dockerfile")

        if not os.path.exists(dockerfile_path):
            print(f"[esign] Dockerfile not found: {dockerfile_path}", file=sys.stderr)
            return False

        cmd = [
            "docker", "build",
            "-t", self.config.image_name,
            "-f", dockerfile_path,
            str(Path(dockerfile_path).parent),
        ]
        print(f"[esign] Building image: {' '.join(cmd)}")
        result = subprocess.run(cmd)
        return result.returncode == 0

    def _build_run_command(self, device_path: Optional[str]) -> List[str]:
        c = self.config
        # eDOSign (noVNC mode) acquires a lock file next to the input PDF and
        # writes the signed output there, so /pdfs/input must be writable then.
        # In CLI/web signing mode keep it read-only (we never mutate the input).
        input_mount = f"{os.path.abspath(c.pdf_input_dir)}:/pdfs/input"
        if not c.enable_novnc:
            input_mount += ":ro"
        cmd = [
            "docker", "run",
            "--name", c.container_name,
            "--rm",
            "-v", input_mount,
            "-v", f"{os.path.abspath(c.pdf_output_dir)}:/pdfs/output",
        ]

        if c.privileged:
            cmd.append("--privileged")
            # Mount host udev so libusb inside the container can resolve device
            # metadata — without this the cyberjack IFD handler gets libudev fd=0
            # and fails with "Open Port 0x200000 Failed".
            if os.path.exists("/run/udev"):
                cmd += ["-v", "/run/udev:/run/udev:ro"]
        elif device_path:
            cmd += ["--device", f"{device_path}:{device_path}"]
            # Also expose the full usb bus directory for libusb enumeration
            bus_dir = "/".join(device_path.split("/")[:5])
            cmd += ["-v", f"{bus_dir}:{bus_dir}"]

        if c.enable_novnc:
            cmd += [
                "-p", f"{c.novnc_port}:6080",
                "-p", f"{c.vnc_port}:5900",
                "-p", "5000:5000",   # upload service (upload.py)
            ]
            # Run detached so the noVNC desktop keeps serving in the background.
            cmd.insert(2, "-d")
            cmd += ["-e", "ENABLE_NOVNC=1"]

        cmd += c.extra_docker_args
        cmd.append(c.image_name)
        return cmd

    def run(self, sign_file: Optional[str] = None) -> int:
        """
        Start the e-signing Docker container.

        If sign_file is given it is passed as CMD to the container.
        Set config.privileged=False to restrict to --device passthrough only
        (card may not be detected without full USB access).
        """

        device_path = resolve_usb_device(self.config)
        if device_path:
            print(f"[esign] Found smartcard reader at: {device_path}", flush=True)
        else:
            print(
                "[esign] WARNING: Smartcard reader not detected via lsusb. "
                "Container may not have access to the reader.",
                file=sys.stderr, flush=True,
            )

        os.makedirs(self.config.pdf_input_dir, exist_ok=True)
        os.makedirs(self.config.pdf_output_dir, exist_ok=True)

        self._stop_existing()

        cmd = self._build_run_command(device_path)
        if sign_file:
            cmd.append(sign_file)

        print(f"[esign] Starting container: {' '.join(cmd)}", flush=True)
        sys.stdout.flush()
        result = subprocess.run(cmd)

        if self.config.enable_novnc and result.returncode == 0:
            print(
                f"\n[esign] eDOSign uruchamia się w tle.\n"
                f"[esign] eDOSign (GUI):  http://localhost:{self.config.novnc_port}/vnc.html\n"
                f"[esign] Upload PDF:    http://localhost:5000\n"
                f"[esign] Logi:          docker logs -f {self.config.container_name}\n"
                f"[esign] Stop:          docker rm -f {self.config.container_name}",
                flush=True,
            )
        return result.returncode

    def stop(self) -> None:
        subprocess.run(
            ["docker", "rm", "-f", self.config.container_name],
            capture_output=True,
        )

    def _stop_existing(self) -> None:
        self.stop()

    def status(self) -> str:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Status}}", self.config.container_name],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return "not_running"
        return result.stdout.strip()

    def logs(self, follow: bool = False, tail: Optional[str] = None) -> None:
        cmd = ["docker", "logs", self.config.container_name]
        if follow:
            cmd.append("-f")
        if tail is not None:
            cmd += ["--tail", tail]
        print(f"[esign] Logs: {' '.join(cmd)}", flush=True)
        subprocess.run(cmd)
