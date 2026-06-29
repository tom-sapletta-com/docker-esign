# docker-esign


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.1.3-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.10-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-2.5h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.0988 (5 commits)
- 👤 **Human dev:** ~$247 (2.5h @ $100/h, 30min dedup)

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

# Uruchom kontener (auto-wykrywa czytnik, domyślnie --privileged)
docker-esign run

# Podpisz konkretny plik (pdfs/input/ → pdfs/output/)
docker-esign run --file dokument.pdf

# Bez trybu uprzywilejowanego (tylko --device; karta może nie być wykryta)
docker-esign run --no-privileged

# GUI przez noVNC (http://localhost:6080)
docker-esign run --novnc

# Status / logi
docker-esign status
docker-esign logs
```

### Interfejs webowy (upload → podpis → download)

```bash
docker compose up         # http://localhost:5000
```

Wgrywasz PDF, a serwer w 4 krokach: sprawdza **czytnik** → wykrywa **kartę**
(ATR) → **podpisuje** → **weryfikuje** podpis i pokazuje **podgląd** PDF.

## Tryby podpisu

| Metoda | Kiedy | Wynik |
|:--|:--|:--|
| `pkcs11` | karta obecna + moduł PKCS#11 rozpoznaje kartę | podpis **kwalifikowany** |
| `software` | brak karty/modułu | prawdziwy podpis PAdES certyfikatem self-signed (**niekwalifikowany**, ale `intact=OK`) |
| `copy` | PDF nieczytelny dla pyhanko | kopia bez podpisu |

Każdy podpis jest weryfikowany **dwoma niezależnymi bibliotekami**:
**pyhanko** (integralność, ważność, zaufanie) oraz **endesive** (cross-check
hash/podpis) — gdy obie potwierdzą integralność, pewność jest większa
(odpowiedź zawiera pole `validation.endesive`).

## Podpis kwalifikowany e-Dowód

Stock `opensc-pkcs11.so` **nie rozpoznaje** karty e-Dowód (`Unsupported card`,
historyczne bajty `GCPC` = aplet PWPW). Wymagany jest oficjalny stack z gov.pl:

- **eDOSign** + **e-dowód menedżer** (`.run`, tylko 64-bit, Ubuntu/Debian/CentOS)
  z [gov.pl/web/mswia/oprogramowanie-do-pobrania](https://www.gov.pl/web/mswia/oprogramowanie-do-pobrania)
- Karta jest chroniona **PACEv2** — wymaga **CAN** (6 cyfr z karty) do nawiązania kanału.

### Oficjalny eDOSign przez noVNC (zalecane dla podpisu kwalifikowanego)

Obraz może wbudować oficjalną aplikację **eDOSign** (Java/JavaFX) i udostępnić jej
GUI w przeglądarce przez noVNC. Karta jest przekazywana do kontenera, a Ty
podpisujesz interaktywnie (CAN + PIN) w zaufanej, rządowej aplikacji.

```bash
# Umieść instalatory w gov/ (z gov.pl):
#   gov/eDOSign-1.13.13.run
#   gov/e-dowod-4.3.4.run
docker-esign build           # wbuduje eDOSign do obrazu
docker-esign run --novnc     # uruchamia desktop z eDOSign w tle
# → otwórz http://localhost:6080/vnc.html

# lub:
docker compose up edosign
```

Wymaga internetu (eDOSign pobiera listy TSL/CA przy starcie).

### Alternatywnie: bezpośredni moduł PKCS#11

```bash
docker-esign run --file dokument.pdf \
  -e PKCS11_MODULE=/usr/lib/e-dowod-pkcs11-64.so \
  -e EDO_CAN=123456 -e SIGN_PIN=...
```

W interfejsie webowym (`ENABLE_WEB=1`) pola **CAN** i **PIN** są w formularzu.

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
webapp/
  app.py          # Flask: upload → /sign → /download → /preview
  signing.py      # współdzielona logika: reader/card/sign/validate (PKCS#11 + software)
tests/
  test_e2e.py     # 60+ testów e2e (HTTP endpoints, sign, validate, preview)
Dockerfile        # Ubuntu 22.04 + pcscd + opensc + pcsc-cyberjack + pyhanko
entrypoint.sh     # start pcscd → tryb web | CLI signing (signing.py)
docker-compose.yml
pyproject.toml
```

## Diagnostyka

```bash
make doctor    # sprawdza łańcuch: USB → pcscd → czytnik → karta → PKCS#11 → eDOSign
```

Wskazuje warstwę problemu (USB / sterownik / karta / moduł / aplikacja),
więc nie mylisz błędu czytnika z błędem certyfikatu. Na Fedorze **nie** musisz
naprawiać hostowego pcscd — kontener ma własny.

## Testy

```bash
pip install pytest
python3 -m pytest tests/        # uruchamia kontener i testuje pełny flow
```

## Znane ograniczenia

- Docker **nie naprawia** błędu `libusb_open: -3` jeśli host nie może otworzyć urządzenia.
  Testuj z `--privileged`; jeśli zadziała, ogranicz do `--device`.
- Wersje `pcsc-lite` w kontenerze i w aplikacji muszą być zgodne.
- Jeśli wymagane GUI — dodaj noVNC do Dockerfile (opcja `--novnc`).


## License

Licensed under Apache-2.0.
