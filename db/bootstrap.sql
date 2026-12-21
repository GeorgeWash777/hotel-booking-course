\set ON_ERROR_STOP on
\getenv app_password HOTEL_DB_APP_PASSWORD

\if :{?app_password}
    SELECT length(:'app_password') > 0 AS has_password \gset
\else
    \set has_password false
\endif
\if :has_password
\else
    DO $$ BEGIN RAISE EXCEPTION 'Set HOTEL_DB_APP_PASSWORD before running bootstrap.sql'; END; $$;
\endif

-- Serialize initialization. Each migration commits its sentinel with the rest of its changes.
SELECT pg_advisory_lock(174065, 17);

SELECT to_regclass('hotel_booking.bookings') IS NULL AS needs_schema \gset
\if :needs_schema
    \ir 001_schema.sql
\endif

SELECT to_regclass('hotel_booking.audit_log') IS NULL AS needs_operations \gset
\if :needs_operations
    \ir 002_operations.sql
\endif

SELECT NOT EXISTS (
    SELECT FROM information_schema.columns
    WHERE table_schema = 'hotel_booking' AND table_name = 'bookings' AND column_name = 'special_requests'
) AS needs_requests \gset
\if :needs_requests
    \ir 003_booking_requests.sql
\endif

SELECT to_regclass('hotel_booking.mv_monthly_revenue') IS NULL AS needs_reports \gset
\if :needs_reports
    \ir 004_report_views.sql
\endif

SELECT to_regclass('hotel_booking.bookings_arrivals_date_room_idx') IS NULL AS needs_indexes \gset
\if :needs_indexes
    BEGIN;
    \ir 005_report_indexes.sql
    COMMIT;
\endif

SELECT to_regprocedure('hotel_booking.save_draft(integer,integer,date,date,integer[],text)') IS NULL AS needs_permissions \gset
\if :needs_permissions
    \ir 006_app_permissions.sql
\endif

SELECT to_regclass('hotel_booking.bookings_one_checked_in_per_room_idx') IS NULL AS needs_active_stay_index \gset
\if :needs_active_stay_index
    \ir 007_one_active_stay_per_room.sql
\endif

SELECT to_regclass('hotel_booking.stays_no_room_overlap') IS NULL AS needs_stay_intervals \gset
\if :needs_stay_intervals
    \ir 008_actual_stay_intervals.sql
\endif

SELECT 'CREATE ROLE hotel_local LOGIN IN ROLE hotel_staff'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hotel_local')
\gexec
SELECT format('ALTER ROLE hotel_local PASSWORD %L', :'app_password')
\gexec
\unset app_password

SELECT NOT EXISTS (SELECT FROM hotel_booking.hotels)
   AND NOT EXISTS (SELECT FROM hotel_booking.room_types)
   AND NOT EXISTS (SELECT FROM hotel_booking.guests) AS needs_demo \gset
\if :needs_demo
    \ir seed_demo.sql
\endif

\ir refresh_monthly_revenue.sql
SELECT pg_advisory_unlock(174065, 17);
