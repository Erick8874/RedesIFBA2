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
