# docker-esign


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.1.2-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.15-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-1.0h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.1500 (1 commits)
- 👤 **Human dev:** ~$100 (1.0h @ $100/h, 30min dedup)

Generated on 2026-06-29 using [openrouter/qwen/qwen3-coder-next](https://openrouter.ai/qwen/qwen3-coder-next)

---



Python package uruchamiający aplikację do podpisywania PDF w kontenerze Docker z przekazaniem czytnika kart (REINER SCT cyberJack) przez USB passthrough.

## Problem

Na Fedorze 44 `pcscd` nie inicjalizuje czytnika `0c4b:0501` — pojawia się `libusb_open: -3` i core dump. To obejście uruchamia Ubuntu w Dockerze ze swoim `pcscd`.

## Wymagania

- Docker (≥ 20.10)
- Python 3.9+
- Czytnik REINER SCT cyberJack RFID comfort (`0c4b:0501`) podłączony do USB

## Instalacja

```bash
pip install -e .
```

## Użycie

```bash
# Wykryj czytnik
docker-esign detect

# Zbuduj obraz Docker
docker-esign build

# Uruchom kontener (auto-wykrywa czytnik przez lsusb)
docker-esign run

# Podpisz konkretny plik
docker-esign run --file dokument.pdf

# Tryb uprzywilejowany (do testów)
docker-esign run --privileged

# GUI przez noVNC (http://localhost:6080)
docker-esign run --novnc

# Status / logi
docker-esign status
docker-esign logs
```

## Lub przez docker-compose

```bash
# Znajdź urządzenie
lsusb | grep 0c4b:0501
# Zaktualizuj docker-compose.yml → devices:
docker compose up
```

## Struktura

```
docker_esign/
  __init__.py     # eksport publiczny
  config.py       # EsignConfig (dataclass)
  usb.py          # wykrywanie czytnika przez lsusb
  runner.py       # DockerEsignRunner (build/run/status/logs)
  cli.py          # CLI: docker-esign detect|build|run|status|logs
Dockerfile        # Ubuntu 22.04 + pcscd + opensc + libccid
entrypoint.sh     # start pcscd, pcsc_scan, opcjonalne podpisywanie
docker-compose.yml
pyproject.toml
```

## Znane ograniczenia

- Docker **nie naprawia** błędu `libusb_open: -3` jeśli host nie może otworzyć urządzenia.
  Testuj z `--privileged`; jeśli zadziała, ogranicz do `--device`.
- Wersje `pcsc-lite` w kontenerze i w aplikacji muszą być zgodne.
- Jeśli wymagane GUI — dodaj noVNC do Dockerfile (opcja `--novnc`).


## License

Licensed under Apache-2.0.
