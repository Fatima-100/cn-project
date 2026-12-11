COMPOSE := docker compose -f labnet/docker-compose.yml

.PHONY: lab-up lab-down lab-security-up lab-status lint test check-netem

lab-up:
	$(COMPOSE) up -d --build

lab-security-up:
	$(COMPOSE) --profile security up -d --build attacker

lab-down:
	$(COMPOSE) --profile security down -v --remove-orphans

lab-status:
	$(COMPOSE) ps

check-netem:
	bash labnet/check_netem.sh

lint:
	ruff check .

test:
	pytest -v
