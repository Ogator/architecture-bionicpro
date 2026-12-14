CREATE TABLE public.customers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100),
    email VARCHAR(100),
    age NUMERIC,
    gender VARCHAR(10),
    country VARCHAR(100),
    address VARCHAR(255),
    phone VARCHAR(25)
);

COPY public.customers (id, name, email, age, gender, country, address, phone)
FROM '/docker-entrypoint-initdb.d/crm.csv'
WITH (FORMAT CSV, HEADER);

SELECT setval(pg_get_serial_sequence('public.customers', 'id'), max(id))
FROM public.customers;

CREATE ROLE crm_reports LOGIN PASSWORD 'crm_reports_local';
GRANT CONNECT ON DATABASE crm_db TO crm_reports;
GRANT USAGE ON SCHEMA public TO crm_reports;
GRANT SELECT (id) ON public.customers TO crm_reports;
