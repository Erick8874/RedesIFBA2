#!/bin/sh
set -eu

sync_password() {
	service="$1"
	docker compose exec -T "$service" sh -c \
		'psql -U "$POSTGRES_USER" -d postgres' <<'SQL'
\getenv database_role POSTGRES_USER
\getenv database_password POSTGRES_PASSWORD
ALTER ROLE :"database_role" PASSWORD :'database_password';
SQL
}

sync_password db
sync_password zabbix-db
