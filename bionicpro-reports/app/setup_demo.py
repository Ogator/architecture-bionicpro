import json
import logging
import os
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

import clickhouse_connect
import httpx
import psycopg

logger = logging.getLogger(__name__)
FILES = Path("/opt/reports-setup")
RETRYABLE_STATUSES = {404, 408, 429, 500, 502, 503, 504}

INSERT_ACCOUNT = """
INSERT INTO report_access.customer_accounts (issuer, subject, customer_id)
SELECT %(issuer)s, %(subject)s, %(customer_id)s
WHERE NOT EXISTS (
    SELECT 1
    FROM report_access.customer_accounts
    WHERE issuer = %(issuer)s AND customer_id = %(customer_id)s
)
ON CONFLICT (issuer, subject) DO NOTHING
"""


def resolve_accounts(accounts: dict[str, dict[str, int]]) -> list[tuple[str, str, int]]:
    realm = os.environ["KEYCLOAK_REALM"]
    credentials = {
        "client_id": "admin-cli",
        "grant_type": "password",
        "username": os.environ["KEYCLOAK_ADMIN"],
        "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"],
    }
    pending = {
        username: (source, customer_id)
        for source, users in accounts.items()
        for username, customer_id in users.items()
    }
    resolved = []
    deadline = monotonic() + 120
    with httpx.Client(
        base_url=os.environ["KEYCLOAK_SERVER_URL"], timeout=5, trust_env=False
    ) as client:
        while pending:
            try:
                token = (
                    client.post(
                        "/realms/master/protocol/openid-connect/token", data=credentials
                    )
                    .raise_for_status()
                    .json()["access_token"]
                )
                headers = {"Authorization": f"Bearer {token}"}
                for username, (source, customer_id) in list(pending.items()):
                    users = (
                        client.get(
                            f"/admin/realms/{realm}/users",
                            headers=headers,
                            params={"username": username, "exact": "true"},
                        )
                        .raise_for_status()
                        .json()
                    )
                    matches = [
                        user
                        for user in users
                        if user["username"] == username
                        and bool(user.get("federationLink")) == (source == "ldap")
                    ]
                    if len(matches) == 1 and matches[0].get("id"):
                        resolved.append((username, matches[0]["id"], customer_id))
                        del pending[username]
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in RETRYABLE_STATUSES:
                    raise
            except httpx.TransportError:
                pass

            if pending:
                if monotonic() >= deadline:
                    raise RuntimeError(
                        "Keycloak не подтвердил учебные аккаунты: "
                        + ", ".join(sorted(pending))
                    )
                sleep(2)
    return resolved


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    accounts = json.loads((FILES / "demo_accounts.json").read_text(encoding="utf-8"))
    issuer = os.environ["REPORTS_KEYCLOAK_ISSUER"]
    resolved = resolve_accounts(accounts)
    with (
        psycopg.connect(
            os.environ["REPORTS_SETUP_CRM_DSN"], autocommit=True, connect_timeout=5
        ) as crm,
        closing(
            clickhouse_connect.get_client(
                dsn=os.environ["REPORTS_SETUP_CLICKHOUSE_DSN"],
                connect_timeout=5,
                send_receive_timeout=15,
            )
        ) as clickhouse,
    ):
        crm.execute((FILES / "report-access.sql").read_text(encoding="utf-8"))
        for statement in (
            (FILES / "report-reader.sql").read_text(encoding="utf-8").split(";")
        ):
            if statement.strip():
                clickhouse.command(statement)

        with crm.transaction():
            # Проверка занятого клиента и вставка должны выполняться вместе при повторном запуске.
            crm.execute(
                "LOCK TABLE report_access.customer_accounts IN SHARE ROW EXCLUSIVE MODE"
            )
            added = 0
            for username, subject, customer_id in resolved:
                result = crm.execute(
                    INSERT_ACCOUNT,
                    {"issuer": issuer, "subject": subject, "customer_id": customer_id},
                )
                added += result.rowcount
                if result.rowcount == 0:
                    logger.info(
                        "Существующая привязка для %s или клиента %d сохранена",
                        username,
                        customer_id,
                    )
    logger.info(
        "Учебные аккаунты проверены: %d. Добавлено привязок: %d.", len(resolved), added
    )


if __name__ == "__main__":
    main()
