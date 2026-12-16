CREATE USER IF NOT EXISTS reports_api IDENTIFIED WITH sha256_password BY 'reports_api_olap_local';
GRANT SELECT ON reports.report_days TO reports_api;
GRANT SELECT ON reports.prosthesis_report_cdc_daily TO reports_api;
