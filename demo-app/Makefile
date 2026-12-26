IMAGE ?= demo-app:latest
PORT ?= 8000
SMOKE_CONTAINER ?= demo-app-smoke

.PHONY: test run build docker-run docker-smoke

test:
	python3 -m unittest discover -v

run:
	python3 server.py

build:
	docker build -t $(IMAGE) .

docker-run:
	docker run --rm -p $(PORT):8000 $(IMAGE)

docker-smoke:
	@set -e; \
	trap 'docker rm -f $(SMOKE_CONTAINER) >/dev/null 2>&1 || true' EXIT; \
	docker rm -f $(SMOKE_CONTAINER) >/dev/null 2>&1 || true; \
	docker run -d --name $(SMOKE_CONTAINER) -p $(PORT):8000 $(IMAGE) >/dev/null; \
	for i in 1 2 3 4 5 6 7 8 9 10; do \
		if curl -fsS http://127.0.0.1:$(PORT)/health >/dev/null 2>&1; then \
			break; \
		fi; \
		sleep 0.2; \
	done; \
	echo "GET /health:"; \
	curl -fsS http://127.0.0.1:$(PORT)/health; echo ""; \
	echo "GET /fast:"; \
	curl -fsS http://127.0.0.1:$(PORT)/fast; echo ""; \
	echo "GET /slow:"; \
	curl -fsS http://127.0.0.1:$(PORT)/slow; echo ""
