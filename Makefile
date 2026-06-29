IMAGE     := docker-esign-ubuntu
CONTAINER := esign-runner

# Use the venv entrypoint if present, otherwise rely on PATH.
ESIGN := $(shell [ -x .venv/bin/docker-esign ] && echo .venv/bin/docker-esign || echo docker-esign)
PYTHON := $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)
FILE        ?=
DEFAULT_PDF ?= dokument.pdf

.DEFAULT_GOAL := help
.PHONY: help check-cert doctor podpisgov install extract-module build run run-novnc web sign default test test-e2e stop restart restart-novnc logs status clean

help:  ## Show this help
	@echo "docker-esign — dostępne polecenia:"
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | \
	  awk 'BEGIN{FS=":.*## "}{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Przykłady:"
	@echo "  make install            # pip install -e . (w .venv)"
	@echo "  make build              # zbuduj obraz Docker (z eDOSign jeśli gov/*.run)"
	@echo "  make run-novnc          # oficjalny eDOSign w przeglądarce → :6080"
	@echo "  make web                # webowy upload→podpis→download → :5000"
	@echo "  make sign FILE=umowa.pdf  # podpisz pdfs/input/umowa.pdf"
	@echo "  make test               # testy e2e (uruchamia kontener)"

install:  ## Install the Python package into .venv (editable)
	$(PYTHON) -m pip install -e .

check-cert:  ## Headless: sprawdź certyfikaty na karcie (make check-cert CAN=123456)
	@test -n "$(CAN)" || { echo "Uzycie: make check-cert CAN=123456"; exit 1; }
	docker run --rm --privileged $(shell [ -d /run/udev ] && echo "-v /run/udev:/run/udev:ro") --entrypoint="" \
	  -v "$(PWD)/scripts:/scripts:ro" docker-esign-ubuntu bash -c \
	  "rm -f /run/pcscd/pcscd.comm; pcscd 2>/dev/null; sleep 3; python3 -u /scripts/check_cert.py $(CAN)"

doctor:  ## Diagnoza łańcucha e-Dowód (USB→pcscd→czytnik→karta→PKCS#11→eDOSign)
	bash scripts/doctor.sh

extract-module:  ## Extract e-Dowód PKCS#11 module from gov/e-dowod-*.run into gov/edo-module/
	bash scripts/extract-edo-module.sh

build:  ## Build the Docker image
	$(ESIGN) build

stop:  ## Remove the running container
	docker rm -f $(CONTAINER) 2>/dev/null || true
	docker rm -f esign-web esign-edosign esign-podpisgov 2>/dev/null || true

run: stop  ## Run container (auto-detect reader; prints available modes)
	$(ESIGN) run

podpisgov: stop  ## Uruchom PodpisGOV (podpis.gov.pl) — REST :8640 + noVNC :6080
	docker run -d --name esign-podpisgov --privileged $(shell [ -d /run/udev ] && echo "-v /run/udev:/run/udev:ro") \
	  -v "$(PWD)/pdfs:/pdfs" -p 8640:9640 -p 6080:6080 -e ENABLE_PODPISGOV=1 $(IMAGE)
	@echo "PodpisGOV:  otwórz podpis.gov.pl (https://localhost:8640) | dialogi: http://localhost:6080/vnc.html"

run-novnc: stop  ## Run official eDOSign GUI via noVNC (http://localhost:6080)
	$(ESIGN) run --novnc

web: stop  ## Run the web upload/sign/download UI (http://localhost:5000)
	docker run -d --name esign-web --privileged \
	  -v "$(PWD)/pdfs/output:/pdfs/output" -p 5000:5000 -e ENABLE_WEB=1 $(IMAGE)
	@echo "Web UI: http://localhost:5000"

sign: stop  ## Sign a PDF: make sign FILE=name.pdf (from pdfs/input/)
	@test -n "$(FILE)" || { echo "Użycie: make sign FILE=nazwa.pdf"; exit 1; }
	$(ESIGN) run --file "$(FILE)"

default: stop  ## Sign the default test PDF (dokument.pdf) end-to-end
	@mkdir -p pdfs/input pdfs/output
	@test -f "$(DEFAULT_PDF)" && cp -f "$(DEFAULT_PDF)" pdfs/input/ || true
	@test -f pdfs/input/$(DEFAULT_PDF) || { echo "Brak pliku: pdfs/input/$(DEFAULT_PDF)"; exit 1; }
	$(ESIGN) run --file $(DEFAULT_PDF)

test:  ## Sequential integration test — runs each stage and shows logs
	bash tests/integration.sh

test-e2e:  ## Run only the pytest e2e suite (starts a container)
	$(PYTHON) -m pytest tests/test_e2e.py -q

restart: build stop run  ## Rebuild + restart (CLI mode)

restart-novnc: build stop run-novnc  ## Rebuild + restart (eDOSign noVNC mode)

logs:  ## Follow container logs
	$(ESIGN) logs -f

status:  ## Show container status
	$(ESIGN) status

clean: stop  ## Remove container and generated signed PDFs
	rm -f pdfs/output/*.pdf 2>/dev/null || true
	@echo "Wyczyszczono kontener i pdfs/output/"
