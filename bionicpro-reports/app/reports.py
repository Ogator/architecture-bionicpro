from datetime import date, timedelta
from typing import NamedTuple

from app.access import report_error
from clickhouse_connect.driver.client import Client

FIRST_DAY = date(1970, 1, 1)
LAST_DAY = date(2149, 6, 6)
ONE_DAY = timedelta(days=1)


class ReportRow(NamedTuple):
    day: date
    prosthesis_type: str
    muscle_group: str
    signal_count: int
    total_signal_duration: int
    avg_signal_frequency: float
    avg_signal_amplitude: float


def parse_period(start: str | None, end: str | None) -> tuple[date, date] | None:
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise report_error(400, "Укажите обе границы периода: from и to")

    try:
        first_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as exc:
        raise report_error(400, "Даты должны быть в формате YYYY-MM-DD") from exc
    if first_day.isoformat() != start or end_day.isoformat() != end:
        raise report_error(400, "Даты должны быть в формате YYYY-MM-DD")
    if not FIRST_DAY <= first_day < end_day <= LAST_DAY + ONE_DAY:
        raise report_error(400, "Границы периода выходят за допустимый диапазон")
    return first_day, end_day - ONE_DAY


def load_report(
    clickhouse: Client, customer_id: int, period: tuple[date, date] | None
) -> tuple[date, date, list[ReportRow]]:
    if period is None:
        versions = clickhouse.query(
            """
            SELECT day, version_id
            FROM report_days
            ORDER BY day DESC, published_at DESC, version_id DESC
            LIMIT 1
            """
        ).result_rows
        if not versions:
            raise report_error(409, "Airflow ещё не опубликовал ни одного дня")
        first_day = last_day = versions[0][0]
    else:
        first_day, last_day = period
        versions = clickhouse.query(
            """
            SELECT day, argMax(version_id, tuple(published_at, version_id))
            FROM report_days
            WHERE day BETWEEN {first_day:Date} AND {last_day:Date}
            GROUP BY day
            """,
            parameters={"first_day": first_day, "last_day": last_day},
        ).result_rows
        if len(versions) != (last_day - first_day).days + 1:
            raise report_error(409, "Airflow ещё не опубликовал все дни периода")

    # Закрепляем версии на время чтения, чтобы повторная публикация не меняла результат.
    result = clickhouse.query(
        """
        SELECT day, prosthesis_type, muscle_group, signal_count,
               total_signal_duration, avg_signal_frequency, avg_signal_amplitude
        FROM prosthesis_report_daily
        WHERE customer_id = {customer_id:UInt32}
          AND day BETWEEN {first_day:Date} AND {last_day:Date}
          AND (day, version_id) IN (
              SELECT arrayJoin({versions:Array(Tuple(Date, UUID))})
          )
        ORDER BY day, prosthesis_type, muscle_group
        """,
        parameters={
            "customer_id": customer_id,
            "first_day": first_day,
            "last_day": last_day,
            "versions": list(versions),
        },
    )
    return first_day, last_day, [ReportRow(*row) for row in result.result_rows]
