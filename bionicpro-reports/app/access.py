import re

import httpx
import psycopg
from fastapi import HTTPException

SESSION_COOKIE = "bionicpro_session"
NO_STORE = {"Cache-Control": "no-store"}


def report_error(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail=detail, headers=NO_STORE)


def resolve_customer_id(
    auth_client: httpx.Client, crm_dsn: str, issuer: str, session_id: str | None
) -> int:
    if not session_id or not re.fullmatch(r"[a-f0-9]{64}", session_id):
        raise report_error(401, "Недействительная сессия")

    response = auth_client.get(
        "/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={session_id}"}
    )
    if response.status_code == 401:
        raise report_error(401, "Недействительная сессия")
    response.raise_for_status()
    try:
        user = response.json()
    except ValueError as exc:
        raise report_error(503, "Сервис аутентификации недоступен") from exc

    subject = user.get("sub") if isinstance(user, dict) else None
    if not isinstance(subject, str) or not subject:
        raise report_error(401, "В сессии отсутствует идентификатор аккаунта")

    with psycopg.connect(
        crm_dsn, autocommit=True, connect_timeout=3, options="-c statement_timeout=5000"
    ) as connection:
        row = connection.execute(
            """
            SELECT customer_id
            FROM report_access.customer_accounts
            WHERE issuer = %s AND subject = %s AND active
            """,
            (issuer, subject),
        ).fetchone()

    if row is None:
        raise report_error(403, "У аккаунта нет активной привязки к клиенту CRM")
    return row[0]
