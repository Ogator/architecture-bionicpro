"""Выбор опубликованных версий отчёта и чтение суточных метрик клиента."""

import json
import logging
from datetime import date, timedelta
from typing import NamedTuple
from uuid import UUID

from app.access import report_error
from clickhouse_connect.driver.client import Client
from redis import Redis
from redis.exceptions import RedisError

FIRST_DAY = date(1970, 1, 1)
LAST_DAY = date(2149, 6, 6)
ONE_DAY = timedelta(days=1)
PUBLICATION_REVISION = "reports:publication:revision"
PENDING_PUBLICATIONS = "reports:publication:pending"
CATALOG_TTL = 3600
logger = logging.getLogger(__name__)


class ReportRow(NamedTuple):
    """Суточные метрики клиента по типу протеза и группе мышц."""

    day: date
    prosthesis_type: str
    muscle_group: str
    signal_count: int
    total_signal_duration: int
    avg_signal_frequency: float
    avg_signal_amplitude: float


def parse_period(start: str | None, end: str | None) -> tuple[date, date] | None:
    """Преобразует интервал UTC [from, to) в пару включённых дат.

    Если обе даты опущены, возвращает None для выбора последнего опубликованного дня.
    """
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise report_error(400, "Укажите обе границы периода: from и to")

    try:
        first_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as exc:
        raise report_error(400, "Даты должны быть в формате YYYY-MM-DD") from exc
    # fromisoformat принимает и другие формы ISO. API использует только YYYY-MM-DD.
    if first_day.isoformat() != start or end_day.isoformat() != end:
        raise report_error(400, "Даты должны быть в формате YYYY-MM-DD")
    if not FIRST_DAY <= first_day < end_day <= LAST_DAY + ONE_DAY:
        raise report_error(400, "Границы периода выходят за допустимый диапазон")
    return first_day, end_day - ONE_DAY


def publication_catalog(clickhouse: Client, redis: Redis) -> dict[str, str]:
    """Возвращает актуальный UUID публикации для каждого дня из кеша или журнала."""
    cache_key = None
    try:
        # Ревизию и наличие незавершённых публикаций читаем одной транзакцией.
        with redis.pipeline() as transaction:
            revision, pending = (
                transaction.get(PUBLICATION_REVISION)
                .scard(PENDING_PUBLICATIONS)
                .execute()
            )
        # Airflow ставит отметку до записи в ClickHouse. Пока она стоит, читаем журнал напрямую.
        if not pending:
            cache_key = f"reports:catalog:{revision or 'initial'}"
            payload = redis.get(cache_key)
            if payload is not None:
                return json.loads(payload)
    except RedisError:
        logger.warning("Кеш журнала публикаций недоступен")

    # При совпадении времени публикации UUID однозначно задаёт порядок версий.
    rows = clickhouse.query(
        """
        SELECT day, argMax(version_id, tuple(published_at, version_id))
        FROM report_days
        GROUP BY day
        """
    ).result_rows
    catalog = {day.isoformat(): str(version) for day, version in rows}
    # Если за время чтения журнала ревизия сменилась, новый запрос возьмёт другой ключ.
    if cache_key is not None:
        try:
            redis.set(cache_key, json.dumps(catalog), ex=CATALOG_TTL)
        except RedisError:
            logger.warning("Не удалось записать кеш журнала публикаций")
    return catalog


def report_snapshot(
    catalog: dict[str, str], period: tuple[date, date] | None
) -> list[tuple[date, UUID]]:
    """Выбирает версии всех дней периода или последнего опубликованного дня.

    Если нужные дни ещё не опубликованы, завершает запрос ошибкой 409.
    """
    if period is None:
        if not catalog:
            raise report_error(409, "Airflow ещё не опубликовал ни одного дня")
        latest = max(catalog)
        return [(date.fromisoformat(latest), UUID(catalog[latest]))]

    first_day, last_day = period
    count = (last_day - first_day).days + 1
    versions = []
    # Порядок дней фиксирован, чтобы ключ S3 не зависел от порядка записей в каталоге.
    for offset in range(count):
        day = first_day + timedelta(days=offset)
        version = catalog.get(day.isoformat())
        if version is None:
            raise report_error(409, "Airflow ещё не опубликовал все дни периода")
        versions.append((day, UUID(version)))
    return versions


def load_report(
    clickhouse: Client, customer_id: int, versions: list[tuple[date, UUID]]
) -> list[ReportRow]:
    """Читает метрики клиента по закреплённым версиям опубликованных дней.

    Принимает непустой список пар (день, UUID) от report_snapshot.
    Пустой результат означает, что у клиента за этот период нет сигналов.
    """
    # Фильтр по парам (день, UUID) сохраняет состав отчёта при параллельной перепубликации.
    result = clickhouse.query(
        """
        SELECT day, prosthesis_type, muscle_group, signal_count,
               total_signal_duration, avg_signal_frequency, avg_signal_amplitude
        FROM prosthesis_report_cdc_daily
        WHERE customer_id = {customer_id:UInt32}
          AND matched = 1
          AND day BETWEEN {first_day:Date} AND {last_day:Date}
          AND (day, version_id) IN (
              SELECT arrayJoin({versions:Array(Tuple(Date, UUID))})
          )
        ORDER BY day, prosthesis_type, muscle_group
        """,
        parameters={
            "customer_id": customer_id,
            "first_day": versions[0][0],
            "last_day": versions[-1][0],
            "versions": versions,
        },
    )
    return [ReportRow(*row) for row in result.result_rows]
