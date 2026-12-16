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
