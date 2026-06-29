# Oficjalne oprogramowanie e-Dowód (gov.pl)

Aby zbudować obraz z **podpisem kwalifikowanym** (tryb `--novnc` / eDOSign GUI),
pobierz instalatory z gov.pl i umieść je w tym katalogu:

- `eDOSign-1.13.13.run` — aplikacja podpisu (eDOSign)
- `e-dowod-4.3.4.run` — e-dowód menedżer (zarządzanie PIN/CAN)

Źródło: <https://www.gov.pl/web/mswia/oprogramowanie-do-pobrania>

Pliki `*.run` są w `.gitignore` (duże, ~190 MB) — nie trafiają do repozytorium.

## Moduł PKCS#11 e-Dowodu (`e-dowod-pkcs11-64.so`)

Natywny moduł PKCS#11 jest dostarczany przez **e-dowód menedżer**
(`e-dowod-*.run`), nie przez eDOSign. Instalator Qt **nie działa w Docker build**
(pada gdy stdin = /dev/null), więc wyodrębniamy moduł raz na hoście:

```bash
make extract-module      # → gov/edo-module/e-dowod-pkcs11-64.so (+ e-dowod_can)
make build               # obraz wbuduje moduł do /opt/edo-module/
```

Obraz auto-wykrywa moduł (`PKCS11_MODULE=/opt/edo-module/e-dowod-pkcs11-64.so`).

**Headless PACE przez API — NIE DZIAŁA (zweryfikowane).** Moduł eksportuje
`C_SetCAN` i `C_EstablishSecureConnection`, ale **oba zwracają
`CKR_FUNCTION_NOT_SUPPORTED` (0x54)** — także po `C_OpenSession`. CAN jest
wstrzykiwany przez oficjalny helper `e-dowod_can` kanałem **QSharedMemory**,
więc nie da się ustawić CAN bezpośrednim wywołaniem PKCS#11. **Podpis
kwalifikowany robisz przez eDOSign (`make run-novnc`)** — tam wpisujesz CAN,
a PIN na PIN-padzie czytnika.

```bash
make check-cert CAN=123456    # headless: co DA się sprawdzić bez GUI
```

Narzędzie rzetelnie (przez **PC/SC**, ATR) rozróżnia warstwy:

| Sygnał | Znaczenie |
|:--|:--|
| PC/SC: brak czytnika | **BRAK CZYTNIKA** (USB/sterownik) |
| PC/SC: czytnik bez karty | **BRAK KARTY** — włóż e-Dowód |
| PC/SC: czytnik + karta (ATR) | sprzęt OK; moduł PWPW ładuje się |
| `C_SetCAN` → `0x54` | API nie steruje PACE → użyj eDOSign noVNC |

Czyli headlessowo potwierdzasz, że **czytnik/karta/moduł działają** (więc brak
okna PIN2 to nie wina sprzętu) — sam CAN/PIN i wykrycie certyfikatu podpisu
realizuje eDOSign. Pliki `gov/edo-module/*` są w `.gitignore`.

## Bez tych plików

Obraz **zbuduje się bez nich** — pominięty zostanie tylko wbudowany eDOSign.
Działają wtedy: wykrywanie czytnika/karty, podpis programowy (PAdES,
niekwalifikowany), walidacja (pyhanko + endesive), web UI i CLI. Podpis
kwalifikowany e-Dowód wymaga oficjalnego eDOSign (powyżej) albo modułu
PKCS#11 (`PKCS11_MODULE=` + `EDO_CAN=`).

## PodpisGOV (podpis.gov.pl) — NOWE, web-serwer

Nowsza oficjalna apka **PodpisGOV** (NexU/DSS) to lokalny serwer HTTPS na
**:8640** z REST API — działa w Dockerze headless (REST), a dialogi PIN/wyboru
certyfikatu (JavaFX) obsługujesz przez noVNC.

```bash
# rozpakuj pobrane z https://podpis.gov.pl do gov/podpisgovpl/
make build
make podpisgov     # → https://localhost:8640/rest/version  + noVNC :6080
```

Przepływ: otwierasz **podpis.gov.pl** w przeglądarce → łączy się z
`https://localhost:8640` (port przekazany z kontenera) → PodpisGOV rozmawia z
kartą; PIN wpisujesz w oknie (noVNC) lub na PIN-padzie. REST:
`/rest/version` (bez auth), `/rest/certificates` (wymaga sesji z UI).
Katalog `gov/podpisgovpl/*` jest w `.gitignore` (285 MB).
