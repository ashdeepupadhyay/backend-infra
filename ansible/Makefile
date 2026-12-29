PYTHON ?= python3
ANSIBLE_BIN ?= .venv/bin

.PHONY: venv targets-up ping run verify targets-down

venv:
	rm -rf .venv
	$(PYTHON) -m venv .venv
	$(ANSIBLE_BIN)/pip install -q --upgrade pip
	$(ANSIBLE_BIN)/pip install -q ansible-core

targets-up:
	mkdir -p .ssh && chmod 700 .ssh
	@test -f .ssh/id_ed25519 || ssh-keygen -t ed25519 -N "" -f .ssh/id_ed25519 -q
	docker compose up -d --build
	sleep 1

ping:
	$(ANSIBLE_BIN)/ansible web -m ping

run:
	$(ANSIBLE_BIN)/ansible-playbook playbook.yml

verify:
	curl -fsS http://127.0.0.1:8101/health
	curl -fsS http://127.0.0.1:8102/health

targets-down:
	docker compose down
