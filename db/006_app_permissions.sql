BEGIN;

SET LOCAL client_encoding TO 'UTF8';

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hotel_staff') THEN
        CREATE ROLE hotel_staff NOLOGIN;
    END IF;
END;
$$;

CREATE FUNCTION hotel_booking.save_draft(
    p_booking_id integer,
    p_room_id integer,
    p_check_in date,
    p_check_out date,
    p_guests integer[],
    p_requests text
)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, hotel_booking, pg_temp
AS $$
DECLARE
    current_rate numeric;
    draft_id integer;
BEGIN
    SELECT nightly_rate INTO STRICT current_rate
    FROM hotel_booking.rooms WHERE room_id = p_room_id;

    IF p_booking_id IS NULL THEN
        INSERT INTO hotel_booking.bookings (
            room_id, check_in_date, check_out_date, agreed_nightly_rate, special_requests
        )
        VALUES (p_room_id, p_check_in, p_check_out, current_rate, nullif(btrim(p_requests), ''))
        RETURNING booking_id INTO draft_id;
    ELSE
        UPDATE hotel_booking.bookings
        SET room_id = p_room_id, check_in_date = p_check_in, check_out_date = p_check_out,
            agreed_nightly_rate = current_rate, special_requests = nullif(btrim(p_requests), '')
        WHERE booking_id = p_booking_id AND status = 'draft'
        RETURNING booking_id INTO draft_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Редактировать можно только черновик брони' USING ERRCODE = '22023';
        END IF;
        DELETE FROM hotel_booking.booking_guests WHERE booking_id = draft_id;
    END IF;

    INSERT INTO hotel_booking.booking_guests (booking_id, guest_id)
    SELECT draft_id, guest_id FROM unnest(p_guests) AS guests(guest_id);

    RETURN draft_id;
END;
$$;

CREATE FUNCTION hotel_booking.delete_draft(p_booking_id integer)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, hotel_booking, pg_temp
AS $$
BEGIN
    DELETE FROM hotel_booking.bookings WHERE booking_id = p_booking_id AND status = 'draft';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Удалить можно только черновик брони' USING ERRCODE = '22023';
    END IF;
END;
$$;

CREATE FUNCTION hotel_booking.refresh_revenue()
RETURNS void
LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, hotel_booking, pg_temp
AS $$
    REFRESH MATERIALIZED VIEW hotel_booking.mv_monthly_revenue;
$$;

-- These operations delegate just the approved writes to the schema owner.
ALTER FUNCTION hotel_booking.confirm_booking(integer, integer[]) SECURITY DEFINER;
ALTER FUNCTION hotel_booking.confirm_booking(integer, integer[]) SET search_path = pg_catalog, hotel_booking, pg_temp;
ALTER FUNCTION hotel_booking.check_in_booking(integer, numeric, timestamptz) SECURITY DEFINER;
ALTER FUNCTION hotel_booking.check_in_booking(integer, numeric, timestamptz) SET search_path = pg_catalog, hotel_booking, pg_temp;
ALTER FUNCTION hotel_booking.check_out_booking(integer, timestamptz) SECURITY DEFINER;
ALTER FUNCTION hotel_booking.check_out_booking(integer, timestamptz) SET search_path = pg_catalog, hotel_booking, pg_temp;
ALTER FUNCTION hotel_booking.cancel_booking(integer) SECURITY DEFINER;
ALTER FUNCTION hotel_booking.cancel_booking(integer) SET search_path = pg_catalog, hotel_booking, pg_temp;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA hotel_booking FROM PUBLIC;
GRANT USAGE ON SCHEMA hotel_booking TO hotel_staff;
GRANT SELECT ON
    hotel_booking.hotels, hotel_booking.room_types, hotel_booking.rooms, hotel_booking.guests,
    hotel_booking.bookings, hotel_booking.booking_guests, hotel_booking.payments, hotel_booking.stays,
    hotel_booking.v_booking_details, hotel_booking.mv_monthly_revenue
TO hotel_staff;

GRANT DELETE ON hotel_booking.hotels, hotel_booking.rooms, hotel_booking.room_types, hotel_booking.guests TO hotel_staff;
GRANT INSERT (name, city, address) ON hotel_booking.hotels TO hotel_staff;
GRANT INSERT (hotel_id, room_type_id, room_number, nightly_rate) ON hotel_booking.rooms TO hotel_staff;
GRANT INSERT (name, max_guests) ON hotel_booking.room_types TO hotel_staff;
GRANT INSERT (first_name, last_name, phone, email) ON hotel_booking.guests TO hotel_staff;
GRANT UPDATE (name, city, address) ON hotel_booking.hotels TO hotel_staff;
GRANT UPDATE (room_number, nightly_rate) ON hotel_booking.rooms TO hotel_staff;
GRANT UPDATE (name) ON hotel_booking.room_types TO hotel_staff;
GRANT UPDATE (first_name, last_name, phone, email) ON hotel_booking.guests TO hotel_staff;

GRANT EXECUTE ON FUNCTION
    hotel_booking.save_draft(integer, integer, date, date, integer[], text),
    hotel_booking.delete_draft(integer),
    hotel_booking.confirm_booking(integer, integer[]),
    hotel_booking.check_in_booking(integer, numeric, timestamptz),
    hotel_booking.check_out_booking(integer, timestamptz),
    hotel_booking.cancel_booking(integer),
    hotel_booking.refresh_revenue()
TO hotel_staff;

COMMIT;
