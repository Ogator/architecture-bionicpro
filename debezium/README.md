# Репликация CRM для отчётности

PostgreSQL передаёт изменения из WAL через Debezium в Kafka. ClickHouse читает Kafka через `KafkaEngine`. Airflow использует реплику клиентов внутри ClickHouse при подготовке суточных отчётов. Проверка привязки аккаунта к клиенту по-прежнему выполняется в CRM при запросе и скачивании отчёта.

```mermaid
flowchart LR
    CRM[PostgreSQL CRM] -->|pgoutput| Connect[Kafka Connect и Debezium]
    Connect -->|bionicpro.crm.cdc| Kafka[Kafka]
    Kafka --> Queue[ClickHouse KafkaEngine]
    Queue --> Ingest[Materialized View событий CRM]
    Ingest --> Events[Реплика ID клиентов]
    Events --> MartView[Materialized View отчётов]
    Airflow[Airflow и суточные метрики] --> MartView
    MartView --> Mart[Витрина ClickHouse]
    Mart --> API[API отчётов]
```

## Запуск

`docker compose --profile reports up -d --build` запускает весь стенд. Контейнер `reports-cdc-setup` создаёт публикацию PostgreSQL и объекты ClickHouse, регистрирует коннектор [bionicpro-crm](crm-connector.json) и ждёт запуска его задачи. При обновлении стенда таблица прежней витрины переименовывается с сохранением опубликованных версий и ключей уже сформированных PDF.

Debezium один раз читает начальный снимок `public.customers`, затем передаёт вставки, изменения и удаления из WAL. Сообщение Kafka содержит ID клиента и метаданные события. Служебная таблица `report_cdc.snapshot_marker` содержит одну строку и позволяет получить признак `snapshot = 'last'`, даже если клиентов пока нет.

Топик `bionicpro.crm.cdc` имеет одну партицию, чтобы снимок и изменения поступали в одном порядке. `crm_cdc_events_mv` переносит операции и их Kafka offset в `reports.crm_cdc_events`. Airflow сверяет признак завершения снимка и выбирает последний уже применённый offset. На нём `prosthesis_report_cdc_mv` сопоставляет каждую группу метрик с последней операцией по ID клиента. API читает только строки, у которых `matched = 1`. Повторная доставка сообщения с тем же offset не удваивает метрики.

Изменения CRM доступны для следующего расчёта после доставки в ClickHouse. Существующий PDF остаётся привязан к своей опубликованной версии. Для пересчёта исторического дня используйте [backfill Airflow](../airflow/README.md#загрузка-учебных-данных-за-прошлые-дни).

## Проверка

```bash
docker compose logs reports-cdc-setup
docker compose exec kafka-connect curl -fsS \
  http://localhost:8083/connectors/bionicpro-crm/status
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server kafka:9092 --describe --topic bionicpro.crm.cdc
docker compose exec olap_db clickhouse-client \
  --user reports_etl --password reports_etl_local --database reports \
  --query "SELECT countIf(snapshot = 'last') > 0 AS snapshot_ready,
                  uniqExactIf(customer_id, is_customer = 1 AND operation = 'r') AS initial_customers
           FROM crm_cdc_events"
```

На чистом стенде после инициализации ожидается `snapshot_ready = 1` и `initial_customers = 1000`. При остановке коннектора смотрите `docker compose logs kafka-connect`. Kafka сохраняет события и позиции Connect в именованном томе. PostgreSQL хранит позицию чтения в слоте `bionicpro_crm_cdc` и проверяет лимит удержания WAL в 1 ГБ на контрольной точке. При потере слота требуется заново инициализировать CDC с согласованными позициями PostgreSQL, Kafka Connect и ClickHouse.
