BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'crm_cdc') THEN
        CREATE ROLE crm_cdc WITH LOGIN REPLICATION PASSWORD 'crm_cdc_local';
    END IF;
END;
$$;

CREATE SCHEMA IF NOT EXISTS report_cdc;

-- Одна служебная строка гарантирует событие завершения снимка даже при пустой CRM.
CREATE TABLE IF NOT EXISTS report_cdc.snapshot_marker (
    id INTEGER PRIMARY KEY
);
INSERT INTO report_cdc.snapshot_marker (id) VALUES (1) ON CONFLICT DO NOTHING;

GRANT CONNECT ON DATABASE crm_db TO crm_cdc;
GRANT USAGE ON SCHEMA public, report_cdc TO crm_cdc;
GRANT SELECT (id) ON public.customers, report_cdc.snapshot_marker TO crm_cdc;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_publication WHERE pubname = 'bionicpro_crm_cdc') THEN
        CREATE PUBLICATION bionicpro_crm_cdc
            FOR TABLE public.customers, report_cdc.snapshot_marker
            WITH (publish = 'insert, update, delete');
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'crm_reports') THEN
        REVOKE SELECT (id) ON public.customers FROM crm_reports;
    END IF;
END;
$$;

COMMIT;
