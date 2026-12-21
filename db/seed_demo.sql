\set ON_ERROR_STOP on
\set booking_count 800
\set slot_days 30
\if :{?seed_date}
\else
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date AS seed_date \gset
\endif
\ir seed_data.sql
