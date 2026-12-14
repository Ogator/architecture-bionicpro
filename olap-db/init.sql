CREATE DATABASE IF NOT EXISTS reports;

CREATE TABLE IF NOT EXISTS reports.emg_sensor_data (
    user_id UInt32,
    prosthesis_type String,
    muscle_group String,
    signal_frequency UInt32,
    signal_duration UInt32,
    signal_amplitude Decimal(5, 2),
    signal_time DateTime('UTC')
) ENGINE = MergeTree
PARTITION BY toYYYYMM(signal_time)
ORDER BY (signal_time, user_id);

INSERT INTO reports.emg_sensor_data
SELECT user_id, prosthesis_type, muscle_group, signal_frequency,
       signal_duration, signal_amplitude, signal_time
FROM file(
    'olap.csv',
    'CSVWithNames',
    'user_id UInt32, prosthesis_type String, muscle_group String, signal_frequency UInt32, signal_duration UInt32, signal_amplitude Decimal(5, 2), signal_time DateTime(\'UTC\')'
);

CREATE TABLE IF NOT EXISTS reports.crm_customer_snapshot (
    snapshot_id UUID,
    customer_id UInt32,
    loaded_at DateTime('UTC') DEFAULT now()
) ENGINE = MergeTree
ORDER BY (snapshot_id, customer_id)
TTL loaded_at + INTERVAL 7 DAY;

CREATE TABLE IF NOT EXISTS reports.daily_report_candidates (
    candidate_id UUID,
    day Date,
    customer_id UInt32,
    prosthesis_type String,
    muscle_group String,
    matched UInt8,
    signal_count UInt64,
    total_signal_duration UInt64,
    avg_signal_frequency Float64,
    avg_signal_amplitude Float64,
    loaded_at DateTime('UTC') DEFAULT now()
) ENGINE = MergeTree
ORDER BY (candidate_id, day, customer_id, prosthesis_type, muscle_group)
TTL loaded_at + INTERVAL 7 DAY;

CREATE TABLE IF NOT EXISTS reports.prosthesis_report_daily (
    customer_id UInt32,
    day Date,
    version_id UUID,
    prosthesis_type String,
    muscle_group String,
    signal_count UInt64,
    total_signal_duration UInt64,
    avg_signal_frequency Float64,
    avg_signal_amplitude Float64
) ENGINE = MergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (customer_id, day, version_id, prosthesis_type, muscle_group);

CREATE TABLE IF NOT EXISTS reports.report_days (
    day Date,
    version_id UUID,
    published_at DateTime64(6, 'UTC') DEFAULT now64(6, 'UTC')
) ENGINE = MergeTree
ORDER BY (day, published_at, version_id);

CREATE USER IF NOT EXISTS reports_etl IDENTIFIED WITH sha256_password BY 'reports_etl_local';
GRANT SELECT ON reports.emg_sensor_data TO reports_etl;
GRANT SELECT, INSERT ON reports.crm_customer_snapshot TO reports_etl;
GRANT SELECT, INSERT ON reports.daily_report_candidates TO reports_etl;
GRANT SELECT, INSERT ON reports.prosthesis_report_daily TO reports_etl;
GRANT SELECT, INSERT ON reports.report_days TO reports_etl;
