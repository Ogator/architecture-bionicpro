import logging
import os
from contextlib import asynccontextmanager, closing
from secrets import compare_digest
from typing import Annotated

import clickhouse_connect
import httpx
import psycopg
from app.access import NO_STORE, SESSION_COOKIE, report_error, resolve_customer_id
from app.pdf import register_report_fonts, render_pdf
from app.reports import load_report, parse_period, publication_catalog, report_snapshot
from app.storage import REPORT_PATH, report_exists, report_key, s3_client, store_report
from botocore.exceptions import BotoCoreError, ClientError
from clickhouse_connect.driver.exceptions import ClickHouseError
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyCookie
from pydantic import BaseModel
from redis import Redis

logger = logging.getLogger(__name__)
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.crm_dsn = os.environ["REPORTS_CRM_DSN"]
    app.state.issuer = os.environ["REPORTS_KEYCLOAK_ISSUER"]
    app.state.bucket = os.environ["REPORTS_S3_BUCKET"]
    app.state.cdn_url = os.environ["REPORTS_CDN_URL"].rstrip("/")
    app.state.cdn_secret = os.environ["REPORTS_CDN_SECRET"].encode()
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
        closing(s3_client()) as s3,
        Redis.from_url(
            os.environ["REPORTS_REDIS_URL"],
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
        ) as redis,
    ):
        app.state.auth_client = auth_client
        app.state.clickhouse = clickhouse
        app.state.s3 = s3
        app.state.redis = redis
        yield


app = FastAPI(title="BionicPRO Reports API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("REPORTS_FRONTEND_ORIGIN", "http://localhost:3000")],
    allow_credentials=True,
    allow_methods=["GET"],
)


class ReportError(BaseModel):
    detail: str


class ReportDownload(BaseModel):
    download_url: str


def current_customer(
    request: Request, session_id: Annotated[str | None, Depends(session_cookie)]
) -> int:
    state = request.app.state
    try:
        return resolve_customer_id(
            state.auth_client, state.crm_dsn, state.issuer, session_id
        )
    except (httpx.HTTPError, psycopg.Error) as exc:
        logger.warning("Ошибка зависимости сервиса отчётов: %s", type(exc).__name__)
        raise report_error(503, "Сервис отчётов временно недоступен") from exc


@app.get(
    "/reports",
    summary="Получить ссылку на отчёт о работе протеза",
    response_model=ReportDownload,
    responses={
        200: {
            "description": "Ссылка на PDF за опубликованный период",
            "headers": {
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
    response: Response,
    customer_id: Annotated[int, Depends(current_customer)],
    start: Annotated[
        str | None, Query(alias="from", description="Первый день UTC, YYYY-MM-DD")
    ] = None,
    end: Annotated[
        str | None, Query(alias="to", description="Правая граница UTC, YYYY-MM-DD")
    ] = None,
) -> ReportDownload | Response:
    """Без дат используется последний опубликованный день. Правая граница исключается."""
    state = request.app.state
    # Клиент уже определён по серверной сессии и активной привязке в CRM.
    if any(key not in {"from", "to"} for key in request.query_params):
        raise report_error(400, "Поддерживаются только параметры from и to")
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise report_error(400, "Каждая граница периода указывается один раз")
    period = parse_period(start, end)
    try:
        # Каталог версий обычно читается из Redis. Если хотя бы один день
        # запрошенного периода ещё не опубликован, выбор версий вернёт 409.
        catalog = publication_catalog(state.clickhouse, state.redis)
        versions = report_snapshot(catalog, period)
        # Ключ учитывает клиента и версии дней. Перепубликация даёт новый URL.
        key = report_key(customer_id, versions)
        if not report_exists(state.s3, state.bucket, key):
            # Метрики читаем из ClickHouse только при отсутствии PDF в S3.
            rows = load_report(state.clickhouse, customer_id, versions)
            if not rows:
                # Период опубликован, но у клиента за это время нет сигналов.
                return Response(status_code=204, headers=NO_STORE)
            pdf = render_pdf(versions[0][0], versions[-1][0], rows)
            store_report(state.s3, state.bucket, key, pdf)
    except (BotoCoreError, ClientError, ClickHouseError) as exc:
        logger.warning("Ошибка зависимости сервиса отчётов: %s", type(exc).__name__)
        raise report_error(503, "Сервис отчётов временно недоступен") from exc

    # Скачивание идёт через Nginx, который повторно проверяет доступ к PDF.
    response.headers.update(NO_STORE)
    return ReportDownload(download_url=f"{state.cdn_url}/{key}")


@app.get("/internal/report-download", include_in_schema=False)
def authorize_download(
    request: Request,
    customer_id: Annotated[int, Depends(current_customer)],
    x_report_path: Annotated[str, Header()] = "",
    x_reports_cdn_secret: Annotated[str, Header()] = "",
) -> Response:
    state = request.app.state
    path = REPORT_PATH.fullmatch(x_report_path)
    if (
        not compare_digest(state.cdn_secret, x_reports_cdn_secret.encode())
        or path is None
        or int(path["customer_id"]) != customer_id
    ):
        raise report_error(403, "Нет доступа к отчёту")

    origin_url = state.s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": state.bucket, "Key": path["key"]},
        ExpiresIn=60,
    )
    return Response(
        status_code=204, headers={**NO_STORE, "X-Report-Origin": origin_url}
    )
