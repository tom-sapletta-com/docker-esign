"""CLI entry point for docker-esign."""

import argparse
import sys
from .config import EsignConfig
from .runner import DockerEsignRunner
from .usb import find_usb_device


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="docker-esign",
        description="Run PDF e-signing app in Docker with smartcard USB passthrough",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build_p = subparsers.add_parser("build", help="Build the Docker image")
    build_p.add_argument("--dockerfile", default=None, help="Path to Dockerfile")

    run_p = subparsers.add_parser("run", help="Run the e-signing container")
    run_p.add_argument("--file", "-f", default=None, help="PDF file to sign (relative to input dir)")
    run_p.add_argument(
        "--no-privileged", action="store_true",
        help="Disable privileged mode (card may not be detected — use --device instead)",
    )
    run_p.add_argument("--novnc", action="store_true", help="Enable noVNC web GUI on port 6080")
    run_p.add_argument("--input-dir", default="./pdfs/input", help="Host directory with input PDFs")
    run_p.add_argument("--output-dir", default="./pdfs/output", help="Host directory for signed PDFs")
    run_p.add_argument("--image", default="docker-esign-ubuntu", help="Docker image name")

    subparsers.add_parser("status", help="Show container status")

    logs_p = subparsers.add_parser("logs", help="Show container logs")
    logs_p.add_argument("--follow", "-f", action="store_true", help="Follow log output (like tail -f)")
    logs_p.add_argument("--tail", "-n", default=None, metavar="N", help="Show last N lines (default: all)")

    detect_p = subparsers.add_parser("detect", help="Detect smartcard reader via lsusb")
    detect_p.add_argument("--vendor", default="0c4b", help="USB vendor ID")
    detect_p.add_argument("--product", default="0501", help="USB product ID")

    args = parser.parse_args()

    if args.command == "detect":
        result = find_usb_device(args.vendor, args.product)
        if result:
            bus, device = result
            print(f"Found: /dev/bus/usb/{bus.zfill(3)}/{device.zfill(3)}")
        else:
            print(f"Not found: {args.vendor}:{args.product}", file=sys.stderr)
            sys.exit(1)
        return

    config = EsignConfig()

    if args.command in ("run",):
        config.pdf_input_dir = args.input_dir
        config.pdf_output_dir = args.output_dir
        config.image_name = args.image
        config.enable_novnc = args.novnc

    runner = DockerEsignRunner(config)

    try:
        if args.command == "build":
            ok = runner.build_image(args.dockerfile)
            sys.exit(0 if ok else 1)

        elif args.command == "run":
            if args.no_privileged:
                config.privileged = False
            rc = runner.run(sign_file=args.file)
            sys.exit(rc)

        elif args.command == "status":
            print(runner.status())

        elif args.command == "logs":
            runner.logs(follow=args.follow, tail=args.tail)

    except KeyboardInterrupt:
        print("\n[esign] Przerwano.", file=sys.stderr)
        runner.stop()
        sys.exit(130)


if __name__ == "__main__":
    main()
