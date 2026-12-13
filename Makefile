.PHONY: up down status logs provision wait-zabbix test validate demo restore-db restore-dns chaos-latency chaos-errors chaos-reset

ADMIN_TOKEN ?= $(shell sed -n 's/^ADMIN_TOKEN=//p' .env 2>/dev/null | tail -n 1)
export ADMIN_TOKEN

up:
	docker build -t clab-cafeplanalto-router:latest ./routers
	docker compose up -d --wait db zabbix-db
	bash scripts/sync_database_passwords.sh
	docker compose up -d --build --remove-orphans
	docker compose exec -T grafana sh -c 'grafana cli admin reset-admin-password "$$GF_SECURITY_ADMIN_PASSWORD"'
	$(MAKE) provision
	@community="$${SNMP_COMMUNITY:-$$(sed -n 's/^SNMP_COMMUNITY=//p' .env 2>/dev/null | head -n 1)}"; \
	sudo env SNMP_COMMUNITY="$${community:-labpublic}" containerlab deploy -t cafeplanalto.clab.yml

provision: wait-zabbix
	docker compose --profile manual up -d --build --force-recreate zabbix-provision
	@attempt=0; \
	while :; do \
		state="$$(docker inspect --format='{{.State.Status}}' clab-cafeplanalto-zabbix-provision 2>/dev/null || true)"; \
		if [ "$$state" = exited ] || [ "$$state" = dead ]; then break; fi; \
		if [ "$$attempt" -ge 120 ]; then \
			docker compose logs --tail=80 zabbix-provision; \
			echo "Zabbix provisioning did not finish" >&2; \
			exit 1; \
		fi; \
		attempt=$$((attempt + 1)); \
		sleep 5; \
	done; \
	exit_code="$$(docker inspect --format='{{.State.ExitCode}}' clab-cafeplanalto-zabbix-provision)"; \
	if [ "$$exit_code" -ne 0 ]; then \
		docker compose logs --tail=80 zabbix-provision; \
		exit "$$exit_code"; \
	fi

wait-zabbix:
	@attempt=0; \
	while [ "$$(docker inspect --format='{{.State.Health.Status}}' clab-cafeplanalto-zabbix-web 2>/dev/null)" != healthy ]; do \
		attempt=$$((attempt + 1)); \
		if [ "$$attempt" -ge 60 ]; then \
			docker compose logs --tail=80 zabbix-web; \
			echo "Zabbix frontend did not become healthy" >&2; \
			exit 1; \
		fi; \
		sleep 5; \
	done

down:
	sudo containerlab destroy -t cafeplanalto.clab.yml
	docker compose down

status:
	docker compose ps

logs:
	docker compose logs -f --tail=100

restore-db:
	docker start clab-cafeplanalto-db
	docker compose up -d --force-recreate route-init-db postgres-exporter route-init-postgres-exporter zabbix-agent-db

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
