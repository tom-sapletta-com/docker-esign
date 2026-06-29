IMAGE   := docker-esign-ubuntu
CONTAINER := esign-runner

.PHONY: build run run-novnc stop restart restart-novnc logs status

build:
	docker-esign build

stop:
	docker rm -f $(CONTAINER) 2>/dev/null || true

run: stop
	docker-esign run

run-novnc: stop
	docker-esign run --novnc

restart: build stop run

restart-novnc: build stop run-novnc

logs:
	docker-esign logs -f

status:
	docker-esign status
