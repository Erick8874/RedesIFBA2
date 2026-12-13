import sys
from types import ModuleType
from typing import Any

import pytest

from zabbix.provision import provision


def test_wait_for_api_fails_immediately_on_authentication_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_login(method: str, params: dict[str, Any]) -> Any:
        raise provision.ZabbixAPIError("Incorrect user name or password")

    monkeypatch.setattr(provision, "rpc", reject_login)
    monkeypatch.setattr(
        provision.time,
        "sleep",
        lambda _: pytest.fail("Authentication errors must not be retried"),
    )

    with pytest.raises(RuntimeError, match="Não foi possível autenticar no Zabbix"):
        provision.wait_for_api()


def test_reset_admin_password_updates_password_and_unlocks_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, tuple[str]]] = []

    class Cursor:
        rowcount = 1

        def __enter__(self) -> "Cursor":
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def execute(self, query: str, params: tuple[str]) -> None:
            calls.append((query, params))

    class Connection:
        def __enter__(self) -> "Connection":
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def cursor(self) -> Cursor:
            return Cursor()

    bcrypt = ModuleType("bcrypt")
    bcrypt.gensalt = lambda rounds: b"$2b$10$"
    bcrypt.hashpw = lambda password, salt: b"$2b$10$generated"

    psycopg = ModuleType("psycopg")
    psycopg.connect = lambda **_kwargs: Connection()

    monkeypatch.setitem(sys.modules, "bcrypt", bcrypt)
    monkeypatch.setitem(sys.modules, "psycopg", psycopg)

    provision.reset_admin_password()

    assert len(calls) == 1
    query, params = calls[0]
    assert "UPDATE users" in query
    assert "attempt_failed = 0" in query
    assert params == ("$2b$10$generated",)
