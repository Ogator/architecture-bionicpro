import logging
import os
from contextlib import asynccontextmanager, closing
from typing import Annotated

import clickhouse_connect
import httpx
import psycopg
from app.access import NO_STORE, SESSION_COOKIE, report_error, resolve_customer_id
from app.pdf import register_report_fonts, render_pdf
from app.reports import load_report, parse_period
from clickhouse_connect.driver.exceptions import ClickHouseError
from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyCookie
from pydantic import BaseModel

logger = logging.getLogger(__name__)
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.crm_dsn = os.environ["REPORTS_CRM_DSN"]
    app.state.issuer = os.environ["REPORTS_KEYCLOAK_ISSUER"]
    register_report_fonts()

    with (
        httpx.Client(
            base_url=os.environ["REPORTS_AUTH_URL"], timeout=3, trust_env=False
        ) as auth_client,
        closing(
            clickhouse_connect.get_client(
                dsn=os.environ["REPORTS_CLICKHOUSE_DSN"],
                connect_timeout=3,
                send_receive_timeout=15,
                autogenerate_session_id=False,
                form_encode_query_params=True,
            )
        ) as clickhouse,
    ):
        app.state.auth_client = auth_client
        app.state.clickhouse = clickhouse
        yield


app = FastAPI(title="BionicPRO Reports API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("REPORTS_FRONTEND_ORIGIN", "http://localhost:3000")],
    allow_credentials=True,
    allow_methods=["GET"],
    expose_headers=["Content-Disposition"],
)


class ReportError(BaseModel):
    detail: str


@app.get(
    "/reports",
    summary="Скачать отчёт о работе протеза",
    response_class=Response,
    responses={
        200: {
            "description": "Отчёт с сигналами за опубликованный период",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            },
            "headers": {
                "Content-Disposition": {"schema": {"type": "string"}},
                "Cache-Control": {"schema": {"type": "string", "example": "no-store"}},
            },
        },
        204: {
            "description": "Период опубликован, у клиента нет сигналов",
            "headers": {
                "Cache-Control": {"schema": {"type": "string", "example": "no-store"}},
            },
        },
        400: {"model": ReportError, "description": "Некорректные параметры периода"},
        401: {"model": ReportError, "description": "Недействительная сессия"},
        403: {
            "model": ReportError,
            "description": "Нет активной привязки к клиенту CRM",
        },
        409: {
            "model": ReportError,
            "description": "Запрошенный период ещё не опубликован",
        },
        503: {
            "model": ReportError,
            "description": "Сервис отчётов временно недоступен",
        },
    },
)
def get_report(
    request: Request,
    session_id: Annotated[str | None, Depends(session_cookie)],
    start: Annotated[
        str | None, Query(alias="from", description="Первый день UTC, YYYY-MM-DD")
    ] = None,
    end: Annotated[
        str | None, Query(alias="to", description="Правая граница UTC, YYYY-MM-DD")
    ] = None,
) -> Response:
    """Без дат используется последний опубликованный день. Правая граница исключается."""
    state = request.app.state
    try:
        customer_id = resolve_customer_id(
            state.auth_client, state.crm_dsn, state.issuer, session_id
        )
        if any(key not in {"from", "to"} for key in request.query_params):
            raise report_error(400, "Поддерживаются только параметры from и to")
        if len(request.query_params.multi_items()) != len(request.query_params):
            raise report_error(400, "Каждая граница периода указывается один раз")
        first_day, last_day, rows = load_report(
            state.clickhouse, customer_id, parse_period(start, end)
        )
    except (httpx.HTTPError, psycopg.Error, ClickHouseError) as exc:
        logger.warning("Ошибка зависимости сервиса отчётов: %s", type(exc).__name__)
        raise report_error(503, "Сервис отчётов временно недоступен") from exc

    if not rows:
        return Response(status_code=204, headers=NO_STORE)

    return Response(
        render_pdf(first_day, last_day, rows),
        media_type="application/pdf",
        headers={
            **NO_STORE,
            "Content-Disposition": f'attachment; filename="prosthesis-{first_day}-{last_day}.pdf"',
        },
    )
