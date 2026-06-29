# docker-esign


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.1.3-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.10-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-2.5h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.0988 (5 commits)
- 👤 **Human dev:** ~$247 (2.5h @ $100/h, 30min dedup)

Generated on 2026-06-29 using [openrouter/qwen/qwen3-coder-next](https://openrouter.ai/qwen/qwen3-coder-next)

---

Podpisywanie PDF kartą **e-Dowód** (REINER SCT cyberJack) w kontenerze Docker.
Kontener ma własny `pcscd` + skompilowany sterownik `pcsc-cyberjack`, więc działa
nawet gdy hostowy `pcscd` nie inicjalizuje czytnika (`libusb_open: -3` na Fedorze).

Wbudowane są **dwie oficjalne aplikacje rządowe** do podpisu kwalifikowanego:
- **eDOSign** (PWPW, JavaFX) — przez noVNC w przeglądarce
- **PodpisGOV** (podpis.gov.pl, NexU/DSS) — lokalny serwer REST + noVNC

oraz **podpis programowy** (pyhanko) do testów całego przepływu bez karty.

---

## Co uruchomić — szybki start

```bash
make install          # pip install -e . (w .venv)
make build            # zbuduj obraz Docker
make doctor           # diagnoza: USB → pcscd → czytnik → karta → moduł → aplikacje
```

Potem wybierz tryb:

| Polecenie | Co robi | Adres |
|:--|:--|:--|
| `make web` | webowy upload → podpis (software/PKCS#11) → download | http://localhost:5000 |
| `make run-novnc` | **eDOSign** GUI w przeglądarce (podpis kwalifikowany) | http://localhost:6080/vnc.html |
| `make podpisgov` | **PodpisGOV** (REST + dialogi przez noVNC) | https://localhost:8640 + :6080 |
| `make sign FILE=x.pdf` | CLI: podpisz `pdfs/input/x.pdf` → `pdfs/output/` | — |
| `make check-cert CAN=123456` | headless: stan czytnika/karty + diagnoza PACE | — |
| `make test` | sekwencyjny test integracyjny (9 etapów) | — |

`make help` pokazuje wszystkie polecenia.

## Adresy i dostęp (ważne — http vs https!)

Każdy tryb publikuje **inne porty**. Otwórz dokładnie ten URL — inaczej dostaniesz
`ERR_CONNECTION_REFUSED`.

| Tryb (`make …`) | Otwórz w przeglądarce | Protokół | Porty |
|:--|:--|:--|:--|
| `web` | `http://localhost:5000` | **http** | 5000 |
| `run-novnc` (eDOSign) | `http://localhost:6080/vnc.html` | **http** | 6080, 5900, 5000 |
| `podpisgov` | `https://localhost:8640` oraz `http://localhost:6080/vnc.html` | 8640 = **https**, 6080 = **http** | 8640, 6080, 5900 |

Najczęstsze pomyłki dające „refused":
- **`https://localhost:6080`** — noVNC to **http**, nie https.
- **`localhost:8640` przy `run-novnc`** — port 8640 ma **tylko** `make podpisgov`; eDOSign jest pod **6080**.
- **za wcześnie** — usługi wstają ~5–15 s po `make …`; odczekaj i odśwież.

Sprawdź czy działa, zanim otworzysz:
```bash
docker ps                                   # kontener esign-* powinien być „Up"
curl -sf http://localhost:6080/vnc.html      # noVNC (eDOSign / podpisgov)
curl -sk https://localhost:8640/rest/version # PodpisGOV → {"version":"1.5.5.4"...}
make logs                                    # logi entrypoint (który tryb, adresy)
```

## Czy wszystko działa? (stan, uczciwie)

| Funkcja | Status | Uwagi |
|:--|:--|:--|
| Wykrycie czytnika + karty (ATR) | ✅ działa | przez własny pcscd + cyberjack |
| Podpis **programowy** (PAdES, niekwalifikowany) | ✅ działa | walidacja pyhanko **i** endesive; 64 testy e2e ✓ |
| Walidacja + podgląd PDF (web) | ✅ działa | `/sign`, `/download`, `/preview` |
| **eDOSign** GUI (noVNC) | ✅ działa | GUI się renderuje; CAN+PIN w aplikacji |
| **PodpisGOV** REST (headless) | ✅ działa | `/rest/version` → 1.5.5.4 przez socat |
| Moduł PKCS#11 e-Dowodu ładuje się | ✅ działa | `Manufacturer: PWPW S.A.` |
| Podpis kwalifikowany **headless** (pyhanko + moduł) | ❌ **nie działa** | moduł zwraca `CKR_FUNCTION_NOT_SUPPORTED` na `C_SetCAN`; CAN idzie tylko przez GUI (eDOSign/PodpisGOV) |
| Czytnik po wielu sesjach | ⚠️ bywa zacięty | „Open Port Failed" — **przełącz USB** (firmware) |

**Wniosek:** podpis **kwalifikowany** e-Dowodem robisz przez **GUI** (eDOSign noVNC
lub PodpisGOV) — tam podajesz CAN i PIN. Podpis **programowy** (do testów pipeline'u)
działa w pełni headless.

## Jak przetestować obie aplikacje

### 0. Przygotowanie (raz)

Pobierz oficjalne pliki z gov.pl i umieść w `gov/` (są w `.gitignore`):
```
gov/eDOSign-1.13.13.run      # eDOSign (gov.pl/web/mswia/oprogramowanie-do-pobrania)
gov/e-dowod-4.3.4.run        # e-dowód menedżer (dostarcza moduł PKCS#11)
gov/podpisgovpl/             # rozpakowany PodpisGOV (podpis.gov.pl)
```
```bash
make extract-module   # wyciąga e-dowod-pkcs11-64.so z menedżera do gov/edo-module/
make build            # wbudowuje eDOSign + PodpisGOV + moduł do obrazu
make doctor           # potwierdź: [✓] czytnik, [✓] karta, [✓] moduł, [✓] eDOSign
```

Włóż kartę e-Dowód do czytnika. Jeśli `make doctor` pokaże **CZYTNIK ZACIĘTY** —
odłącz i podłącz czytnik USB, powtórz.

### A. eDOSign (PWPW) — przez noVNC

```bash
make run-novnc
# otwórz w przeglądarce:  http://localhost:6080/vnc.html
```
W pulpicie uruchomi się eDOSign. Wskaż PDF z `/pdfs`, podaj **CAN** (6 cyfr z awersu
karty) → wpisz **PIN** (na PIN-padzie czytnika lub w oknie) → podpis kwalifikowany.
Plik wynikowy w `pdfs/`.

```bash
make logs                          # podgląd logów (docker logs -f esign-runner)
make stop                          # zatrzymanie
```

### B. PodpisGOV (podpis.gov.pl) — REST + noVNC

```bash
make podpisgov
# REST:    https://localhost:8640/rest/version   (powinno zwrócić wersję 1.5.5.4)
# dialogi: http://localhost:6080/vnc.html
```
**NIE otwieraj `localhost:8640` bezpośrednio** — to lokalny serwer, nie strona.
Wszystkie endpointy poza `/rest/version` zwracają **401 Unauthorized** (z designu,
NexU wymaga sesji z oficjalnego frontendu). Poprawny przepływ:

1. **Zaufaj certyfikatowi** (jednorazowo): otwórz `https://localhost:8640/rest/version`,
   zaakceptuj ostrzeżenie o certyfikacie (self-signed) — zobaczysz `{"version":"1.5.5.4"...}`.
2. **Otwórz oficjalną stronę**: `https://podpis.gov.pl` — wykryje Twój lokalny
   PodpisGOV (`localhost:8640`), wylistuje certyfikaty z karty, wybierzesz dokument.
3. **PIN**: okno PIN (JavaFX) pojawi się na pulpicie kontenera → `http://localhost:6080/vnc.html`
   (albo wpisujesz na PIN-padzie czytnika).

> **401 / Whitelabel Error na `localhost:8640` = normalne.** Nie używasz tego portu
> ręcznie — używa go strona podpis.gov.pl. Publiczny jest tylko `/rest/version`.

> **Uwaga:** PodpisGOV możesz też uruchomić **bezpośrednio na hoście** (`bash gov/podpisgovpl/PodpisGOV`).
> Jeśli to robisz, host trzyma port 8640 — wtedy nie uruchamiaj jednocześnie wersji
> kontenerowej (kolizja portu). Używasz jednej albo drugiej.

### C. Diagnoza headless (bez GUI) — czy karta/certyfikat są OK

```bash
make check-cert CAN=<twój_CAN>
```
Rozróżnia (kody PACE + niezależny PC/SC): **BRAK CZYTNIKA** / **BRAK KARTY** /
**CZYTNIK ZACIĘTY** / moduł nie steruje PACE przez API (→ użyj GUI). Potwierdza
headlessowo, że czytnik, karta i moduł PWPW działają — więc brak okna PIN2 w GUI
nie wynika ze sprzętu.

## Podpis programowy (test pipeline'u bez karty)

```bash
make web      # http://localhost:5000  — upload PDF → podpis → walidacja → podgląd
```
4 kroki: **czytnik** → **karta** (ATR) → **podpisywanie** → **weryfikacja**
(pyhanko + endesive). Bez karty/CAN-u używa certyfikatu programowego (niekwalifikowany,
ale kryptograficznie prawidłowy — `intact=OK`).

| Metoda | Kiedy | Wynik |
|:--|:--|:--|
| `pkcs11` | karta + moduł rozpoznają (przez GUI) | podpis **kwalifikowany** |
| `software` | brak karty/CAN-u | prawdziwy podpis PAdES self-signed (**niekwalifikowany**) |
| `copy` | PDF nieczytelny dla pyhanko | kopia bez podpisu |

## Testy

```bash
make test        # sekwencyjny: install → build → start → sign → validate → e2e (logi na każdym etapie)
make test-e2e    # tylko pytest (64 testy e2e — endpointy HTTP, podpis, walidacja, podgląd)
```

## Diagnostyka

```bash
make doctor    # USB → pcscd → czytnik → karta → moduł PKCS#11 → eDOSign — wskazuje warstwę problemu
```
Na Fedorze/Ubuntu **nie** musisz naprawiać hostowego `pcscd` — kontener ma własny.

## Struktura

```
docker_esign/        pakiet Python: CLI, runner Dockera, wykrywanie USB
webapp/
  app.py             Flask: upload → /sign → /download → /preview
  signing.py         logika: reader/card/sign/validate (PKCS#11 + software + endesive)
scripts/
  doctor.sh          diagnoza łańcucha e-Dowód
  check_cert.py      headless: stan czytnika/karty/PACE
  extract-edo-module.sh   wyciąga moduł PKCS#11 z menedżera
  integration.sh     sekwencyjny make test
tests/test_e2e.py    64 testy e2e
Dockerfile           Ubuntu 22.04 + pcscd + cyberjack + pyhanko/endesive
                     + eDOSign + PodpisGOV + moduł e-Dowód + noVNC
entrypoint.sh        tryby: web | CLI | --novnc (eDOSign) | PodpisGOV
gov/                 oficjalne pliki gov.pl (gitignored) + README
```

## Znane ograniczenia

- **Podpis kwalifikowany headless** (sam skrypt, bez GUI) nie jest możliwy:
  moduł e-Dowodu nie pozwala ustawić CAN przez API (`C_SetCAN` → `FUNCTION_NOT_SUPPORTED`);
  CAN wstrzykuje wyłącznie oficjalne GUI (eDOSign/PodpisGOV przez kanał QSharedMemory).
- Czytnik cyberJack bywa **zacięty** po sesji (firmware) — ratuje fizyczne przełączenie USB.
- `gov/*` (instalatory ~190 MB, PodpisGOV ~285 MB) są w `.gitignore` — pobierasz je sam z gov.pl.
- Obrazy bez plików `gov/*` budują się, ale bez eDOSign/PodpisGOV/modułu (działa tylko podpis programowy).

## License

Licensed under Apache-2.0.
