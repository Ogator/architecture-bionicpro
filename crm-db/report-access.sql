BEGIN;

CREATE SCHEMA IF NOT EXISTS report_access;

CREATE TABLE IF NOT EXISTS report_access.customer_accounts (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    customer_id INTEGER NOT NULL REFERENCES public.customers(id),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (issuer, subject)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'reports_api') THEN
        CREATE ROLE reports_api LOGIN PASSWORD 'reports_api_crm_local';
    END IF;
END;
$$;

GRANT CONNECT ON DATABASE crm_db TO reports_api;
GRANT USAGE ON SCHEMA report_access TO reports_api;
GRANT SELECT ON report_access.customer_accounts TO reports_api;

COMMIT;
