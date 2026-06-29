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

**Headless (bez VNC) — DZIAŁA:** moduł wymaga ustawienia CAN przez własną
funkcję `C_SetCAN` (PACEv2). Okazało się, że jest ona **wywoływalna przez
`dlsym`**, więc `signing.py` woła ją przez ctypes (kolejność: `C_Initialize` →
`C_GetSlotList` → `C_SetCAN`) zanim pyhanko otworzy sesję — moduł wystawia wtedy
token podpisu, a pyhanko podpisuje. PIN wpisujesz na **PIN-padzie czytnika**.

```bash
make check-cert CAN=123456    # headless: czy certyfikat podpisu jest widoczny?
```

Narzędzie rozróżnia każdy błąd (kody `C_SetCAN`, baza 0x52, + cross-check PC/SC):

| Kod | Znaczenie |
|:--|:--|
| `0x00` | OK — PACE nawiązane |
| `0x53` | **BŁĘDNY CAN** (karta jest, CAN niepoprawny) |
| `0x54` | **BRAK KARTY** — a jeśli PC/SC widzi kartę: **CZYTNIK ZACIĘTY** (przełącz USB) |
| `0x56` | brak czytnika |
| `0x57` | timeout | `0x58` czytnik odłączony | `0x59` anulowano |

W fazie podpisu rozróżniane są też: błędny PIN2, PIN zablokowany, PIN wygasł,
brak aktywnego certyfikatu podpisu.

Alternatywnie **eDOSign przez noVNC** (`make run-novnc`) — oficjalne GUI, też
robi C_SetCAN. Pliki `gov/edo-module/*` są w `.gitignore` (binaria własnościowe).

## Bez tych plików

Obraz **zbuduje się bez nich** — pominięty zostanie tylko wbudowany eDOSign.
Działają wtedy: wykrywanie czytnika/karty, podpis programowy (PAdES,
niekwalifikowany), walidacja (pyhanko + endesive), web UI i CLI. Podpis
kwalifikowany e-Dowód wymaga oficjalnego eDOSign (powyżej) albo modułu
PKCS#11 (`PKCS11_MODULE=` + `EDO_CAN=`).
