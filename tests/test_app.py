import asyncio
import logging
import re

from pydantic import ValidationError
import pytest

from httpx import ASGITransport, AsyncClient

from app import main
from app.main import ChaosSettings, OrderRequest


async def make_request(method: str, path: str, **kwargs):
    async with AsyncClient(
        transport=ASGITransport(app=main.app),
        base_url="http://testserver",
    ) as client:
        return await client.request(method, path, **kwargs)


def test_order_request_rejects_invalid_quantity() -> None:
    with pytest.raises(ValidationError):
        OrderRequest(produto_id=1, quantidade=0)


def test_chaos_settings_accepts_assignment_failure_scenarios() -> None:
    latency = ChaosSettings(latencia_ms=800)
    errors = ChaosSettings(taxa_erro=0.2)
    assert latency.latencia_ms == 800
    assert errors.taxa_erro == 0.2


@pytest.mark.parametrize(
    "payload",
    [{"latencia_ms": -1}, {"latencia_ms": 5001}, {"taxa_erro": 1.1}],
)
def test_chaos_settings_reject_out_of_range_values(payload: dict[str, int | float]) -> None:
    with pytest.raises(ValidationError):
        ChaosSettings(**payload)


def test_chaos_endpoint_requires_token_and_updates_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "ADMIN_TOKEN", "test-token")
    denied = asyncio.run(
        make_request("POST", "/admin/caos", json={"latencia_ms": 800})
    )
    accepted = asyncio.run(
        make_request(
            "POST",
            "/admin/caos",
            headers={"X-Admin-Token": "test-token"},
            json={"latencia_ms": 800},
        )
    )

    assert denied.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json()["latencia_ms"] == 800


def test_metrics_endpoint_exports_required_series() -> None:
    response = asyncio.run(make_request("GET", "/metrics"))

    assert response.status_code == 200
    assert "http_requests_total" in response.text
    assert "http_request_duration_seconds" in response.text
    assert "pedidos_criados_total" in response.text
    assert "pedidos_valor_reais_total" in response.text
    assert "db_pool_conexoes_em_uso" in response.text


def test_http_logs_correlate_with_w3c_trace_context(caplog: pytest.LogCaptureFixture) -> None:
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    span_id = "00f067aa0ba902b7"
    caplog.set_level(logging.INFO, logger="cafeplanalto.api")

    response = asyncio.run(
        make_request(
            "GET",
            "/ready",
            headers={"traceparent": f"00-{trace_id}-{span_id}-01"},
        )
    )

    request_log = next(
        record
        for record in caplog.records
        if record.name == "cafeplanalto.api" and record.getMessage() == "Requisição HTTP"
    )
    assert response.status_code == 200
    assert request_log.context["trace_id"] == trace_id
    assert re.fullmatch(r"[0-9a-f]{16}", request_log.context["span_id"])
