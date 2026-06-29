# Oficjalne oprogramowanie e-Dowód (gov.pl)

Aby zbudować obraz z **podpisem kwalifikowanym** (tryb `--novnc` / eDOSign GUI),
pobierz instalatory z gov.pl i umieść je w tym katalogu:

- `eDOSign-1.13.13.run` — aplikacja podpisu (eDOSign)
- `e-dowod-4.3.4.run` — e-dowód menedżer (zarządzanie PIN/CAN)

Źródło: <https://www.gov.pl/web/mswia/oprogramowanie-do-pobrania>

Pliki `*.run` są w `.gitignore` (duże, ~190 MB) — nie trafiają do repozytorium.

## Bez tych plików

Obraz **zbuduje się bez nich** — pominięty zostanie tylko wbudowany eDOSign.
Działają wtedy: wykrywanie czytnika/karty, podpis programowy (PAdES,
niekwalifikowany), walidacja (pyhanko + endesive), web UI i CLI. Podpis
kwalifikowany e-Dowód wymaga oficjalnego eDOSign (powyżej) albo modułu
PKCS#11 (`PKCS11_MODULE=` + `EDO_CAN=`).
