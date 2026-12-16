import json
import os
import time
from contextlib import closing
from pathlib import Path

import clickhouse_connect
import httpx
import psycopg

FILES = Path(__file__).parent
CONNECTOR = "/connectors/bionicpro-crm"


def prepare_databases() -> None:
    with psycopg.connect(os.environ["CDC_CRM_DSN"], autocommit=True) as crm:
        crm.execute((FILES / "crm-cdc.sql").read_text(encoding="utf-8"))

    with closing(
        clickhouse_connect.get_client(dsn=os.environ["CDC_CLICKHOUSE_DSN"])
    ) as olap:
        ddl = Path("/opt/clickhouse-crm-cdc.sql").read_text(encoding="utf-8")
        for statement in ddl.split(";"):
            if statement.strip():
                olap.command(statement)


def start_connector(connect: httpx.Client, config: dict[str, str]) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            status = connect.get(f"{CONNECTOR}/config")
            if status.status_code in {200, 404}:
                existing = status.json() if status.status_code == 200 else {}
                if all(existing.get(key) == value for key, value in config.items()):
                    return
                response = connect.put(f"{CONNECTOR}/config", json=config)
                # HTTP-порт Connect открывается до регистрации REST-маршрутов.
                if response.status_code not in {404, 409, 502, 503, 504}:
                    response.raise_for_status()
                    return
            elif status.status_code not in {409, 502, 503, 504}:
                status.raise_for_status()
        except httpx.TransportError:
            pass
        time.sleep(2)
    raise TimeoutError("Kafka Connect не принял конфигурацию коннектора CRM")


def wait_for_connector(connect: httpx.Client) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            response = connect.get(f"{CONNECTOR}/status")
            if response.status_code == 200:
                status = response.json()
                states = [
                    status["connector"]["state"],
                    *(task["state"] for task in status["tasks"]),
                ]
                if "FAILED" in states:
                    raise RuntimeError(
                        "Коннектор CRM завершился с ошибкой. Проверьте kafka-connect."
                    )
                if len(states) > 1 and all(state == "RUNNING" for state in states):
                    return
            elif response.status_code not in {404, 409, 502, 503, 504}:
                response.raise_for_status()
        except httpx.TransportError:
            pass
        time.sleep(2)
    raise TimeoutError("Коннектор CRM не перешёл в состояние RUNNING")


if __name__ == "__main__":
    prepare_databases()
    connector_config = json.loads(
        (FILES / "crm-connector.json").read_text(encoding="utf-8")
    )
    with httpx.Client(
        base_url="http://kafka-connect:8083", timeout=5, trust_env=False
    ) as client:
        start_connector(client, connector_config)
        wait_for_connector(client)
    print("Коннектор CRM зарегистрирован и запущен")
