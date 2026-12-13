from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

API_URL = os.getenv("ZABBIX_API_URL", "http://172.20.99.11:8080/api_jsonrpc.php")
USERNAME = os.getenv("ZABBIX_USERNAME", "Admin")
PASSWORD = os.getenv("ZABBIX_PASSWORD", "zabbix")
ZABBIX_DB_HOST = os.getenv("ZABBIX_DB_HOST", "172.20.99.12")
ZABBIX_DB_PASSWORD = os.getenv("ZABBIX_DB_PASSWORD", "zabbix-local")
SNMP_COMMUNITY = os.getenv("SNMP_COMMUNITY", "labpublic")
token: str | None = None
request_id = 0


class ZabbixAPIUnavailable(RuntimeError):
    pass


class ZabbixAPIError(RuntimeError):
    pass


def reset_admin_password() -> None:
    import bcrypt
    import psycopg

    password_hash = bcrypt.hashpw(
        PASSWORD.encode(),
        bcrypt.gensalt(rounds=10),
    ).decode()
    with psycopg.connect(
        dbname="zabbix",
        user="zabbix",
        password=ZABBIX_DB_PASSWORD,
        host=ZABBIX_DB_HOST,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE users
                SET passwd = %s,
                    attempt_failed = 0,
                    attempt_clock = 0,
                    attempt_ip = ''
                WHERE username = 'Admin'
                """,
                (password_hash,),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Usuário Admin não encontrado no banco do Zabbix")


def rpc(method: str, params: dict[str, Any]) -> Any:
    global request_id
    request_id += 1
    payload: dict[str, Any] = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": request_id,
    }
    if token and method != "user.login":
        payload["auth"] = token
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json-rpc"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ZabbixAPIUnavailable(f"Zabbix API indisponível: {exc}") from exc
    if "error" in result:
        raise ZabbixAPIError(f"Zabbix API {method}: {result['error']}")
    return result["result"]


def wait_for_api() -> None:
    last_error: Exception | None = None
    for _ in range(60):
        try:
            global token
            token = rpc(
                "user.login",
                {"username": USERNAME, "password": PASSWORD},
            )
            return
        except ZabbixAPIError as exc:
            raise RuntimeError(f"Não foi possível autenticar no Zabbix: {exc}") from exc
        except ZabbixAPIUnavailable as exc:
            last_error = exc
            time.sleep(5)
    raise RuntimeError(f"Não foi possível autenticar no Zabbix: {last_error}")


def ensure_group(name: str) -> str:
    groups = rpc("hostgroup.get", {"filter": {"name": [name]}})
    if groups:
        return groups[0]["groupid"]
    result = rpc("hostgroup.create", {"name": name})
    return result["groupids"][0]


def get_template(candidates: list[str]) -> str | None:
    for name in candidates:
        result = rpc("template.get", {"filter": {"host": [name]}})
        if result:
            return result[0]["templateid"]
    return None


def ensure_host(
    name: str,
    group_id: str,
    address: str,
    *,
    snmp: bool = False,
    template_ids: list[str] | None = None,
    macros: list[dict[str, str]] | None = None,
) -> str:
    existing = rpc("host.get", {"filter": {"host": [name]}})
    if existing:
        rpc(
            "host.update",
            {
                "hostid": existing[0]["hostid"],
                "macros": macros or [{"macro": "{$SNMP_COMMUNITY}", "value": SNMP_COMMUNITY}],
            },
        )
        return existing[0]["hostid"]
    interface: dict[str, Any] = {
        "type": 2 if snmp else 1,
        "main": 1,
        "useip": 1,
        "ip": address,
        "dns": "",
        "port": "161" if snmp else "10050",
    }
    if snmp:
        interface["details"] = {
            "version": 2,
            "community": "{$SNMP_COMMUNITY}",
        }
    params: dict[str, Any] = {
        "host": name,
        "name": name,
        "groups": [{"groupid": group_id}],
        "interfaces": [interface],
        "macros": macros or [{"macro": "{$SNMP_COMMUNITY}", "value": SNMP_COMMUNITY}],
    }
    if template_ids:
        params["templates"] = [{"templateid": template_id} for template_id in template_ids]
    return rpc("host.create", params)["hostids"][0]


def ensure_zabbix_server_host(linux_template_id: str) -> None:
    hosts = rpc(
        "host.get",
        {
            "filter": {"host": ["Zabbix server"]},
            "selectParentTemplates": ["templateid"],
        },
    )
    if not hosts:
        raise RuntimeError("Host interno 'Zabbix server' não encontrado.")
    linked_templates = {
        template["templateid"] for template in hosts[0].get("parentTemplates", [])
    }
    if linux_template_id in linked_templates:
        rpc(
            "host.update",
            {
                "hostid": hosts[0]["hostid"],
                "templates_clear": [{"templateid": linux_template_id}],
            },
        )


def ensure_item(host_id: str, name: str, key: str, value_type: int) -> str:
    items = rpc(
        "item.get",
        {"hostids": [host_id], "filter": {"key_": [key]}},
    )
    if items:
        return items[0]["itemid"]
    return rpc(
        "item.create",
        {
            "name": name,
            "key_": key,
            "hostid": host_id,
            "type": 3,
            "value_type": value_type,
            "delay": "30s",
        },
    )["itemids"][0]


def ensure_trigger(
    host_id: str,
    description: str,
    expression: str,
    priority: int,
) -> str:
    triggers = rpc(
        "trigger.get",
        {"hostids": [host_id], "filter": {"description": [description]}},
    )
    if triggers:
        rpc(
            "trigger.update",
            {
                "triggerid": triggers[0]["triggerid"],
                "expression": expression,
                "priority": priority,
            },
        )
        return triggers[0]["triggerid"]
    return rpc(
        "trigger.create",
        {
            "description": description,
            "expression": expression,
            "priority": priority,
        },
    )["triggerids"][0]


def ensure_icmp_monitoring(
    host_id: str,
    host_name: str,
    target: str | None = None,
) -> dict[str, str]:
    suffix = f"[{target}]" if target else ""
    ping_key = f"icmpping{suffix}"
    loss_key = f"icmppingloss{suffix}"
    latency_key = f"icmppingsec{suffix}"
    ensure_item(host_id, "ICMP ping", ping_key, 3)
    ensure_item(host_id, "Perda de pacotes ICMP", loss_key, 0)
    ensure_item(host_id, "Latência ICMP", latency_key, 0)
    triggers = {
        "unavailable": ensure_trigger(
            host_id,
            f"{host_name}: indisponível por ICMP",
            f"last(/{host_name}/{ping_key})=0",
            4,
        ),
        "loss": ensure_trigger(
            host_id,
            f"{host_name}: perda ICMP acima de 20%",
            f"last(/{host_name}/{loss_key})>20",
            2,
        ),
        "latency": ensure_trigger(
            host_id,
            f"{host_name}: latência ICMP acima de 300 ms",
            f"last(/{host_name}/{latency_key})>0.3",
            2,
        ),
    }
    if target:
        stale_items = rpc(
            "item.get",
            {
                "hostids": [host_id],
                "filter": {
                    "key_": ["icmpping", "icmppingloss", "icmppingsec"],
                },
                "output": ["itemid"],
            },
        )
        if stale_items:
            rpc("item.delete", [item["itemid"] for item in stale_items])
    return triggers


def ensure_agent_trigger(host_id: str, host_name: str) -> str:
    return ensure_trigger(
        host_id,
        f"{host_name}: agente indisponível",
        f"last(/{host_name}/agent.ping)=0",
        4,
    )


def ensure_web_scenario(host_id: str) -> None:
    existing = rpc(
        "httptest.get",
        {
            "hostids": [host_id],
            "filter": {"name": ["Jornada de compra - Café Planalto"]},
        },
    )
    if existing:
        return
    rpc(
        "httptest.create",
        {
            "name": "Jornada de compra - Café Planalto",
            "hostid": host_id,
            "delay": "1m",
            "retries": 1,
            "agent": "Zabbix",
            "steps": [
                {
                    "no": 1,
                    "name": "Abrir catálogo",
                    "url": "http://loja.cafeplanalto.lab/produtos",
                    "status_codes": "200",
                    "required": "Café Especial",
                    "timeout": "10s",
                },
                {
                    "no": 2,
                    "name": "Criar pedido",
                    "url": "http://loja.cafeplanalto.lab/pedidos",
                    "posts": '{"produto_id":1,"quantidade":1}',
                    "headers": [
                        {"name": "Content-Type", "value": "application/json"},
                    ],
                    "status_codes": "201",
                    "required": "pedido_id",
                    "timeout": "10s",
                },
            ],
        },
    )


def ensure_web_trigger(host_id: str) -> str:
    scenario = "Jornada de compra - Café Planalto"
    return ensure_trigger(
        host_id,
        "Loja indisponível: jornada web falhou",
        f"last(/web/web.test.fail[{scenario}])<>0",
        4,
    )


def ensure_map(host_ids: dict[str, str], host_down_triggers: dict[str, str]) -> str:
    name = "Café Planalto - topologia"
    positions = {
        "r-matriz": (400, 150),
        "r-filial": (100, 150),
        "dns": (650, 50),
        "web": (650, 150),
        "api": (650, 250),
        "db": (850, 150),
        "cliente-carga": (100, 300),
        "sonda": (100, 400),
    }
    elements = []
    for index, (hostname, (x, y)) in enumerate(positions.items(), start=1):
        if hostname not in host_ids:
            continue
        elements.append(
            {
                "selementid": str(index),
                "elementtype": 0,
                "elements": [{"hostid": host_ids[hostname]}],
                "iconid_off": "1",
                "label": hostname,
                "x": x,
                "y": y,
            }
        )
    by_name = {item["label"]: item["selementid"] for item in elements}
    connections = [
        ("r-filial", "r-matriz", "WAN"),
        ("r-matriz", "dns", "Serviços"),
        ("r-matriz", "web", "Serviços"),
        ("r-matriz", "api", "Serviços"),
        ("r-matriz", "db", "Serviços"),
        ("r-filial", "cliente-carga", "Filial"),
        ("r-filial", "sonda", "Filial"),
    ]
    links_by_pair: dict[frozenset[str], dict[str, Any]] = {}
    for left, right, label in connections:
        if left not in by_name or right not in by_name:
            continue
        trigger_names = {left, right}
        linktriggers = [
            {"triggerid": host_down_triggers[host], "color": "DD0000", "drawtype": 2}
            for host in trigger_names
            if host in host_down_triggers
        ]
        links_by_pair[frozenset((left, right))] = {
            "selementid1": by_name[left],
            "selementid2": by_name[right],
            "drawtype": 0,
            "color": "00AA00",
            "label": label,
            "linktriggers": linktriggers,
        }

    existing = rpc(
        "map.get",
        {
            "output": ["sysmapid"],
            "filter": {"name": [name]},
            "selectSelements": "extend",
            "selectLinks": "extend",
        },
    )
    if existing:
        current = existing[0]
        labels_by_id = {
            element["selementid"]: element.get("label", "")
            for element in current.get("selements", [])
        }
        links = []
        for link in current.get("links", []):
            pair = frozenset(
                (
                    labels_by_id.get(link["selementid1"], ""),
                    labels_by_id.get(link["selementid2"], ""),
                )
            )
            desired = links_by_pair.get(pair)
            if desired:
                links.append(
                    {
                        "selementid1": link["selementid1"],
                        "selementid2": link["selementid2"],
                        "label": desired["label"],
                        "color": desired["color"],
                        "drawtype": desired["drawtype"],
                        "linktriggers": desired["linktriggers"],
                    }
                )
        rpc("map.update", {"sysmapid": current["sysmapid"], "links": links})
        return current["sysmapid"]

    rpc(
        "map.create",
        {
            "name": name,
            "width": 1000,
            "height": 500,
            "label_type": 0,
            "grid_size": 50,
            "grid_show": 1,
            "grid_align": 1,
            "selements": elements,
            "links": list(links_by_pair.values()),
        },
    )
    return rpc("map.get", {"filter": {"name": [name]}})[0]["sysmapid"]


def ensure_dashboard(map_id: str, group_id: str) -> None:
    name = "Café Planalto - infraestrutura"
    if rpc("dashboard.get", {"filter": {"name": [name]}}):
        return
    rpc(
        "dashboard.create",
        {
            "name": name,
            "display_period": 30,
            "auto_start": 0,
            "pages": [
                {
                    "name": "Visão geral",
                    "widgets": [
                        {
                            "type": "map",
                            "name": "Topologia e estado dos enlaces",
                            "x": 0,
                            "y": 0,
                            "width": 36,
                            "height": 14,
                            "fields": [
                                {"type": 8, "name": "sysmapid.0", "value": map_id},
                                {"type": 0, "name": "rf_rate", "value": "30"},
                            ],
                        },
                        {
                            "type": "problems",
                            "name": "Problemas ativos",
                            "x": 36,
                            "y": 0,
                            "width": 36,
                            "height": 14,
                            "fields": [
                                {"type": 0, "name": "show", "value": "3"},
                                {"type": 0, "name": "rf_rate", "value": "30"},
                                {"type": 2, "name": "groupids.0", "value": group_id},
                            ],
                        },
                    ],
                }
            ],
        },
    )


def ensure_telegram_action() -> None:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not bot_token or not chat_id:
        print("Telegram do Zabbix não configurado; defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.")
        return

    media_name = "Café Planalto Telegram"
    media_types = rpc("mediatype.get", {"filter": {"name": [media_name]}})
    if media_types:
        media_type_id = media_types[0]["mediatypeid"]
    else:
        script = """
var params = JSON.parse(value);
var request = new HttpRequest();
request.addHeader('Content-Type: application/json');
var result = request.post(
    'https://api.telegram.org/bot' + params.token + '/sendMessage',
    JSON.stringify({
        chat_id: params.chat_id,
        text: params.subject + '\\n' + params.message
    })
);
if (request.getStatus() < 200 || request.getStatus() >= 300) {
    throw 'Telegram API returned HTTP ' + request.getStatus();
}
return result;
"""
        media_type_id = rpc(
            "mediatype.create",
            {
                "name": media_name,
                "type": 3,
                "parameters": [
                    {"name": "token", "value": bot_token},
                    {"name": "chat_id", "value": chat_id},
                    {"name": "subject", "value": "{ALERT.SUBJECT}"},
                    {"name": "message", "value": "{ALERT.MESSAGE}"},
                ],
                "script": script,
                "timeout": "10s",
                "process_tags": 1,
                "show_event_menu": 0,
                "event_menu_url": "",
                "event_menu_name": "",
                "message_templates": [],
            },
        )["mediatypeids"][0]

    users = rpc(
        "user.get",
        {
            "output": ["userid", "username"],
            "filter": {"username": [USERNAME]},
            "selectMedias": "extend",
        },
    )
    if not users:
        raise RuntimeError(f"Usuário Zabbix {USERNAME!r} não encontrado para notificação.")
    user = users[0]
    medias = user.get("medias", [])
    if not any(media.get("mediatypeid") == media_type_id for media in medias):
        medias.append(
            {
                "mediatypeid": media_type_id,
                "sendto": chat_id,
                "active": 0,
                "severity": 63,
                "period": "1-7,00:00-24:00",
            }
        )
        rpc("user.update", {"userid": user["userid"], "medias": medias})

    action_name = "Café Planalto - problemas de infraestrutura"
    if rpc("action.get", {"filter": {"name": [action_name]}}):
        return
    message_operation = {
        "operationtype": 0,
        "opmessage": {"default_msg": 1, "mediatypeid": media_type_id},
        "opmessage_usr": [{"userid": user["userid"]}],
    }
    rpc(
        "action.create",
        {
            "name": action_name,
            "eventsource": 0,
            "status": 0,
            "filter": {
                "evaltype": 0,
                "conditions": [
                    {
                        "conditiontype": 5,
                        "operator": 5,
                        "value": "3",
                    }
                ],
            },
            "operations": [message_operation],
            "recovery_operations": [message_operation],
        },
    )


def main() -> None:
    reset_admin_password()
    wait_for_api()
    group_id = ensure_group("Café Planalto")
    linux_template = get_template(["Linux by Zabbix agent"])
    snmp_template = get_template(["Generic by SNMP", "Network interfaces by SNMP"])
    nginx_template = get_template(["Nginx by HTTP"])
    postgres_template = get_template(["PostgreSQL by Zabbix agent 2"])
    if not linux_template:
        raise RuntimeError("Template oficial 'Linux by Zabbix agent' não encontrado.")
    if not snmp_template:
        raise RuntimeError("Template SNMP oficial com descoberta de interfaces não encontrado.")
    if not nginx_template:
        raise RuntimeError("Template oficial 'Nginx by HTTP' não encontrado.")
    if not postgres_template:
        raise RuntimeError("Template oficial 'PostgreSQL by Zabbix agent 2' não encontrado.")

    ensure_zabbix_server_host(linux_template)

    definitions = {
        "dns": ("172.20.10.10", False, [linux_template], []),
        "web": (
            "172.20.10.20",
            False,
            [linux_template, nginx_template],
            [
                {"macro": "{$NGINX.STUB_STATUS.HOST}", "value": "172.20.10.20"},
                {"macro": "{$NGINX.STUB_STATUS.PATH}", "value": "/nginx_status"},
                {"macro": "{$NGINX.STUB_STATUS.PORT}", "value": "80"},
            ],
        ),
        "api": ("172.20.10.21", False, [linux_template], []),
        "db": (
            "172.20.10.22",
            False,
            [linux_template, postgres_template],
            [
                {"macro": "{$PG.URI}", "value": "tcp://127.0.0.1:5432"},
                {"macro": "{$PG.USER}", "value": "cafe"},
                {"macro": "{$PG.PASSWORD}", "value": os.getenv("POSTGRES_PASSWORD", "cafeplanalto-local")},
                {"macro": "{$PG.DATABASE}", "value": "cafeplanalto"},
            ],
        ),
        "cliente-carga": ("172.20.20.20", False, [linux_template], []),
        "sonda": ("172.20.20.30", False, [linux_template], []),
        "r-matriz": ("172.20.99.1", True, [snmp_template], []),
        "r-filial": ("10.0.0.2", True, [snmp_template], []),
    }
    host_ids: dict[str, str] = {}
    for name, (address, snmp, templates, macros) in definitions.items():
        host_ids[name] = ensure_host(
            name,
            group_id,
            address,
            snmp=snmp,
            template_ids=templates,
            macros=macros or [{"macro": "{$SNMP_COMMUNITY}", "value": SNMP_COMMUNITY}],
        )

    icmp_targets = {
        "cliente-carga": "172.20.20.20,10",
        "sonda": "172.20.20.30,10",
    }
    icmp_triggers = {
        name: ensure_icmp_monitoring(host_ids[name], name, icmp_targets.get(name))
        for name in ("r-matriz", "r-filial", "cliente-carga", "sonda")
    }
    agent_triggers = {
        name: ensure_agent_trigger(host_ids[name], name)
        for name in ("dns", "web", "api", "db", "cliente-carga", "sonda")
    }
    postgres_tcp_key = "net.tcp.service[tcp,172.20.10.22,5432]"
    ensure_item(host_ids["db"], "PostgreSQL TCP", postgres_tcp_key, 3)
    ensure_trigger(
        host_ids["db"],
        "db: PostgreSQL indisponível por TCP",
        f"last(/db/{postgres_tcp_key})=0",
        4,
    )
    r_filial_unavailable = icmp_triggers["r-filial"]["unavailable"]
    for trigger_id in (
        icmp_triggers["r-filial"]["loss"],
        icmp_triggers["r-filial"]["latency"],
    ):
        rpc(
            "trigger.update",
            {
                "triggerid": trigger_id,
                "dependencies": [{"triggerid": r_filial_unavailable}],
            },
        )
    for name in ("cliente-carga", "sonda"):
        dependencies = [
            {"triggerid": r_filial_unavailable}
        ]
        for trigger_id in (
            agent_triggers[name],
            *icmp_triggers[name].values(),
        ):
            rpc(
                "trigger.update",
                {"triggerid": trigger_id, "dependencies": dependencies},
            )

    ensure_web_scenario(host_ids["web"])
    ensure_web_trigger(host_ids["web"])
    host_down_triggers = {
        name: triggers["unavailable"]
        for name, triggers in icmp_triggers.items()
    }
    host_down_triggers.update(agent_triggers)
    map_id = ensure_map(host_ids, host_down_triggers)
    ensure_dashboard(map_id, group_id)
    ensure_telegram_action()
    print(
        "Provisionamento do Zabbix concluído: hosts, templates, monitoramento ICMP, "
        "triggers, cenário web, mapa e dashboard."
    )


if __name__ == "__main__":
    main()
