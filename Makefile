.PHONY: up down status logs provision test validate demo restore-db restore-dns chaos-latency chaos-errors chaos-reset

ADMIN_TOKEN ?= $(shell sed -n 's/^ADMIN_TOKEN=//p' .env 2>/dev/null | tail -n 1)
export ADMIN_TOKEN

up:
	docker build -t clab-cafeplanalto-router:latest ./routers
	docker compose up -d --build --remove-orphans
	@community="$${SNMP_COMMUNITY:-$$(sed -n 's/^SNMP_COMMUNITY=//p' .env 2>/dev/null | head -n 1)}"; \
	sudo env SNMP_COMMUNITY="$${community:-labpublic}" containerlab deploy -t cafeplanalto.clab.yml

down:
	sudo containerlab destroy -t cafeplanalto.clab.yml
	docker compose down

status:
	docker compose ps

logs:
	docker compose logs -f --tail=100

provision:
	docker compose run --rm zabbix-provision

restore-db:
	docker start clab-cafeplanalto-db
	docker compose up -d --force-recreate route-init-db postgres-exporter zabbix-agent-db

restore-dns:
	docker start clab-cafeplanalto-dns
	docker compose up -d --force-recreate route-init-dns zabbix-agent-dns

test:
	python3 -m pytest -q

validate:
	docker compose config -q
	SNMP_COMMUNITY=labpublic containerlab deploy --dry-run -t cafeplanalto.clab.yml
	python3 -m compileall -q app scripts zabbix/provision notifier tests

demo:
	curl --fail http://127.0.0.1:8080/produtos
	curl --fail -X POST http://127.0.0.1:8080/pedidos \
		-H 'Content-Type: application/json' \
		-d '{"produto_id":1,"quantidade":1}'

chaos-latency:
	curl --fail -X POST http://127.0.0.1:8080/admin/caos \
		-H "X-Admin-Token: $${ADMIN_TOKEN:-somente-laboratorio-local}" \
		-H 'Content-Type: application/json' -d '{"latencia_ms":800}'

chaos-errors:
	curl --fail -X POST http://127.0.0.1:8080/admin/caos \
		-H "X-Admin-Token: $${ADMIN_TOKEN:-somente-laboratorio-local}" \
		-H 'Content-Type: application/json' -d '{"taxa_erro":0.2}'

chaos-reset:
	curl --fail -X POST http://127.0.0.1:8080/admin/caos \
		-H "X-Admin-Token: $${ADMIN_TOKEN:-somente-laboratorio-local}" \
		-H 'Content-Type: application/json' -d '{"latencia_ms":0,"taxa_erro":0}'
