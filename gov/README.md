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
**Uwaga:** moduł wymaga ustawienia CAN przez własną funkcję `C_SetCAN` (PACE),
której standardowe pyhanko nie woła — sloty są puste do czasu jej wywołania.
Dlatego do podpisu kwalifikowanego headless używaj **eDOSign przez noVNC**
(`make run-novnc`), które wykonuje C_SetCAN wewnętrznie. Pliki `gov/edo-module/*`
są w `.gitignore` (binaria własnościowe).

## Bez tych plików

Obraz **zbuduje się bez nich** — pominięty zostanie tylko wbudowany eDOSign.
Działają wtedy: wykrywanie czytnika/karty, podpis programowy (PAdES,
niekwalifikowany), walidacja (pyhanko + endesive), web UI i CLI. Podpis
kwalifikowany e-Dowód wymaga oficjalnego eDOSign (powyżej) albo modułu
PKCS#11 (`PKCS11_MODULE=` + `EDO_CAN=`).
