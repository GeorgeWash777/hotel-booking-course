\set ON_ERROR_STOP on
\set booking_count 800
\set slot_days 30
\if :{?seed_date}
\else
    \set seed_date '2026-12-01'
\endif
\ir seed_data.sql
