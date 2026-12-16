import logging
import os
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from typing import TypedDict
from uuid import UUID, uuid4

import clickhouse_connect
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.sdk import Connection, dag, get_current_context, task
from airflow.timetables.trigger import CronTriggerTimetable
from redis import Redis

LOGGER = logging.getLogger(__name__)
CRM_BATCH_SIZE = 10_000
SYNC_WRITE = {"async_insert": 0, "wait_end_of_query": 1}
PUBLICATION_REVISION = "reports:publication:revision"
PENDING_PUBLICATIONS = "reports:publication:pending"

PREPARE_DAILY_METRICS = """
INSERT INTO daily_report_candidates (
    candidate_id, day, customer_id, prosthesis_type, muscle_group, matched,
    signal_count, total_signal_duration, avg_signal_frequency, avg_signal_amplitude
)
SELECT
    toUUID(%(candidate_id)s), toDate(%(day)s), telemetry.user_id,
    telemetry.prosthesis_type, telemetry.muscle_group, isNotNull(crm.customer_id),
    count(), sum(telemetry.signal_duration), avg(telemetry.signal_frequency),
    avg(telemetry.signal_amplitude)
FROM (
    SELECT user_id, prosthesis_type, muscle_group, signal_duration,
           signal_frequency, signal_amplitude
    FROM emg_sensor_data
    WHERE signal_time >= toDateTime(%(start_epoch)s, 'UTC')
      AND signal_time < toDateTime(%(end_epoch)s, 'UTC')
) AS telemetry
LEFT JOIN (
    SELECT customer_id
    FROM crm_customer_snapshot
    WHERE snapshot_id = toUUID(%(snapshot_id)s)
) AS crm ON telemetry.user_id = crm.customer_id
GROUP BY telemetry.user_id, telemetry.prosthesis_type, telemetry.muscle_group,
         isNotNull(crm.customer_id)
"""

LOAD_REPORT_VERSION = """
INSERT INTO prosthesis_report_daily (
    customer_id, day, version_id, prosthesis_type, muscle_group, signal_count,
    total_signal_duration, avg_signal_frequency, avg_signal_amplitude
)
SELECT customer_id, day, toUUID(%(version_id)s), prosthesis_type, muscle_group,
       signal_count, total_signal_duration, avg_signal_frequency, avg_signal_amplitude
FROM daily_report_candidates
WHERE candidate_id = toUUID(%(candidate_id)s) AND day = toDate(%(day)s) AND matched = 1
"""


class CustomerSnapshot(TypedDict):
    snapshot_id: str
    customer_count: int


class ReportCandidate(TypedDict):
    candidate_id: str
    day: str
    row_count: int
    signal_count: int


class ReportVersion(TypedDict):
    version_id: str
    day: str


def clickhouse_client():
    connection = Connection.get("reports_clickhouse")
    return clickhouse_connect.get_client(
        host=connection.host,
        port=connection.port,
        username=connection.login,
        password=connection.password,
        database=connection.schema,
        secure=connection.conn_type == "https",
    )


def closed_day_interval() -> tuple[datetime, datetime]:
    context = get_current_context()
    start = context.get("data_interval_start")
    end = context.get("data_interval_end")
    if start is None or end is None:
        raise ValueError("Для отчёта нужен интервал данных Airflow.")

    start = datetime.fromtimestamp(start.timestamp(), UTC)
    end = datetime.fromtimestamp(end.timestamp(), UTC)
    if (
        start != datetime.combine(start.date(), datetime.min.time(), UTC)
        or end != start + timedelta(days=1)
        or end > datetime.now(UTC)
    ):
        raise ValueError(
            f"Ожидался закрытый день UTC, получен интервал [{start}, {end})."
        )
    return start, end


@task(multiple_outputs=False)
def extract_customer_ids() -> CustomerSnapshot:
    closed_day_interval()
    # У каждой попытки свой снимок. Повтор запуска не читает частичную выгрузку.
    snapshot_id = uuid4()
    customer_count = 0
    hook = PostgresHook(postgres_conn_id="reports_crm")
    with (
        closing(hook.get_conn()) as crm,
        crm.cursor(name="report_customer_ids") as cursor,
        closing(clickhouse_client()) as olap,
    ):
        cursor.execute("SELECT id FROM public.customers ORDER BY id")
        while rows := cursor.fetchmany(CRM_BATCH_SIZE):
            olap.insert(
                "crm_customer_snapshot",
                [(snapshot_id, customer_id) for (customer_id,) in rows],
                column_names=["snapshot_id", "customer_id"],
                settings=SYNC_WRITE,
            )
            customer_count += len(rows)

    LOGGER.info("Выгружено идентификаторов CRM: %d", customer_count)
    return {"snapshot_id": str(snapshot_id), "customer_count": customer_count}


@task(multiple_outputs=False)
def prepare_daily_metrics(snapshot: CustomerSnapshot) -> ReportCandidate:
    start, end = closed_day_interval()
    candidate_id = str(uuid4())
    day = start.date().isoformat()
    parameters = {
        "snapshot_id": snapshot["snapshot_id"],
        "candidate_id": candidate_id,
        "day": day,
        "start_epoch": int(start.timestamp()),
        "end_epoch": int(end.timestamp()),
    }

    with closing(clickhouse_client()) as olap:
        snapshot_size = olap.command(
            """
            SELECT count()
            FROM crm_customer_snapshot
            WHERE snapshot_id = toUUID(%(snapshot_id)s)
            """,
            parameters={"snapshot_id": snapshot["snapshot_id"]},
        )
        if snapshot_size != snapshot["customer_count"]:
            raise RuntimeError(
                "Снимок CRM неполон. Повторите выгрузку клиентов для этого дня."
            )

        olap.command(
            PREPARE_DAILY_METRICS,
            parameters=parameters,
            settings={**SYNC_WRITE, "join_use_nulls": 1},
        )
        row_count, signal_count, unmatched = olap.query(
            """
            SELECT countIf(matched = 1), sumIf(signal_count, matched = 1),
                   sumIf(signal_count, matched = 0)
            FROM daily_report_candidates
            WHERE candidate_id = toUUID(%(candidate_id)s) AND day = toDate(%(day)s)
            """,
            parameters={"candidate_id": candidate_id, "day": day},
        ).first_row

    if unmatched:
        LOGGER.warning("День %s. Сигналов без клиента в CRM: %d", day, unmatched)
    LOGGER.info(
        "День %s. Подготовлено групп: %d, сигналов: %d", day, row_count, signal_count
    )
    return {
        "candidate_id": candidate_id,
        "day": day,
        "row_count": row_count,
        "signal_count": signal_count,
    }


@task(multiple_outputs=False)
def load_report_version(candidate: ReportCandidate) -> ReportVersion:
    version_id = str(uuid4())
    day = candidate["day"]
    with closing(clickhouse_client()) as olap:
        olap.command(
            LOAD_REPORT_VERSION,
            parameters={
                "candidate_id": candidate["candidate_id"],
                "version_id": version_id,
                "day": day,
            },
            settings=SYNC_WRITE,
        )
        row_count, unique_groups, signal_count = olap.query(
            """
            SELECT count(), uniqExact(tuple(customer_id, prosthesis_type, muscle_group)), sum(signal_count)
            FROM prosthesis_report_daily
            WHERE version_id = toUUID(%(version_id)s) AND day = toDate(%(day)s)
            """,
            parameters={"version_id": version_id, "day": day},
        ).first_row
        expected = (
            candidate["row_count"],
            candidate["row_count"],
            candidate["signal_count"],
        )
        if (row_count, unique_groups, signal_count) != expected:
            raise RuntimeError(
                f"Версия {version_id} за день {day} не прошла проверку полноты и уникальности."
            )

    LOGGER.info(
        "Проверена версия %s за день %s. Строк в витрине: %d",
        version_id,
        day,
        row_count,
    )
    return {"version_id": version_id, "day": day}


@task
def publish_report_day(report: ReportVersion) -> None:
    day = report["day"]
    version_id = report["version_id"]
    run_id = get_current_context()["run_id"]
    with (
        closing(clickhouse_client()) as olap,
        Redis.from_url(
            os.environ["REPORTS_REDIS_URL"], socket_connect_timeout=1, socket_timeout=1
        ) as redis,
    ):
        # Пока публикация не подтверждена, API читает журнал напрямую из ClickHouse.
        redis.sadd(PENDING_PUBLICATIONS, run_id)
        published = olap.command(
            """
            SELECT count()
            FROM report_days
            WHERE day = toDate(%(day)s) AND version_id = toUUID(%(version_id)s)
            """,
            parameters=dict(report),
        )
        if not published:
            # Запись фиксирует готовность дня, даже если в витрине нет строк.
            olap.insert(
                "report_days",
                [(date.fromisoformat(day), UUID(version_id))],
                column_names=["day", "version_id"],
                settings=SYNC_WRITE,
            )
        with redis.pipeline() as transaction:
            transaction.set(PUBLICATION_REVISION, str(uuid4()))
            transaction.srem(PENDING_PUBLICATIONS, run_id)
            transaction.execute()
    LOGGER.info("Опубликована версия %s за день %s", version_id, day)


@dag(
    dag_id="prosthesis_reporting",
    schedule=CronTriggerTimetable(
        "0 0 * * *",
        timezone="UTC",
        interval=timedelta(days=1),
        # Нулевой допуск исключает первый запуск за прошедшую полночь.
        run_immediately=timedelta(0),
    ),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=1)},
    tags=["bionicpro", "reporting"],
)
def prosthesis_reporting():
    """Публикует дневные метрики протезов по клиентам CRM."""
    snapshot = extract_customer_ids()
    candidate = prepare_daily_metrics(snapshot)
    version = load_report_version(candidate)
    publish_report_day(version)


prosthesis_reporting()
