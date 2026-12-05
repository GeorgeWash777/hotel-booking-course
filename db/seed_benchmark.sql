\set ON_ERROR_STOP on
\if :{?booking_count}
\else
    \set booking_count 100000
\endif
\set slot_days 5
\if :{?seed_date}
\else
    \set seed_date '2026-12-01'
\endif
\ir seed_data.sql
