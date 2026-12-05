BEGIN;

SET LOCAL client_encoding TO 'UTF8';

CREATE TABLE hotel_booking.audit_log (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity text NOT NULL CHECK (entity IN ('bookings', 'payments')),
    booking_id integer NOT NULL,
    operation text NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    changed_by text NOT NULL DEFAULT session_user,
    old_row jsonb,
    new_row jsonb
);

CREATE FUNCTION hotel_booking.record_booking_audit()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO hotel_booking.audit_log (entity, booking_id, operation, old_row, new_row)
    VALUES (
        TG_TABLE_NAME,
        CASE WHEN TG_OP = 'DELETE' THEN OLD.booking_id ELSE NEW.booking_id END,
        TG_OP,
        CASE WHEN TG_OP IN ('UPDATE', 'DELETE') THEN to_jsonb(OLD) END,
        CASE WHEN TG_OP IN ('INSERT', 'UPDATE') THEN to_jsonb(NEW) END
    );
    RETURN NULL;
END;
$$;

CREATE TRIGGER bookings_audit
AFTER INSERT OR UPDATE OR DELETE ON hotel_booking.bookings
FOR EACH ROW EXECUTE FUNCTION hotel_booking.record_booking_audit();

CREATE TRIGGER payments_audit
AFTER INSERT OR UPDATE OR DELETE ON hotel_booking.payments
FOR EACH ROW EXECUTE FUNCTION hotel_booking.record_booking_audit();

CREATE FUNCTION hotel_booking.check_guest_capacity()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    capacity integer;
    guest_count integer;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.booking_id = OLD.booking_id THEN
        RETURN NEW;
    END IF;

    -- Lock the parent so concurrent guest additions use the current count.
    SELECT t.max_guests INTO STRICT capacity
    FROM hotel_booking.bookings b
    JOIN hotel_booking.rooms r USING (room_id)
    JOIN hotel_booking.room_types t USING (room_type_id)
    WHERE b.booking_id = NEW.booking_id
    FOR NO KEY UPDATE OF b;

    SELECT count(*) INTO guest_count
    FROM hotel_booking.booking_guests
    WHERE booking_id = NEW.booking_id;

    IF guest_count >= capacity THEN
        RAISE EXCEPTION 'Гостей больше, чем допускает категория номера'
            USING ERRCODE = '23514', CONSTRAINT = 'booking_guest_capacity';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER booking_guests_capacity
BEFORE INSERT OR UPDATE OF booking_id ON hotel_booking.booking_guests
FOR EACH ROW EXECUTE FUNCTION hotel_booking.check_guest_capacity();

CREATE FUNCTION hotel_booking.check_payment_amount()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    total numeric;
BEGIN
    SELECT (check_out_date - check_in_date) * agreed_nightly_rate INTO STRICT total
    FROM hotel_booking.bookings
    WHERE booking_id = NEW.booking_id
    FOR NO KEY UPDATE;

    IF NEW.amount IS DISTINCT FROM total THEN
        RAISE EXCEPTION 'Сумма оплаты должна составлять % руб.', total
            USING ERRCODE = '23514', CONSTRAINT = 'booking_payment_amount';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER payments_match_booking
BEFORE INSERT OR UPDATE OF booking_id, amount ON hotel_booking.payments
FOR EACH ROW EXECUTE FUNCTION hotel_booking.check_payment_amount();

CREATE FUNCTION hotel_booking.confirm_booking(p_booking_id integer, p_guest_ids integer[])
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    current_status text;
BEGIN
    IF coalesce(cardinality(p_guest_ids), 0) = 0 OR array_position(p_guest_ids, NULL) IS NOT NULL THEN
        RAISE EXCEPTION 'Укажите хотя бы одного гостя и заполните весь список'
            USING ERRCODE = '22023';
    END IF;

    SELECT status INTO STRICT current_status
    FROM hotel_booking.bookings
    WHERE booking_id = p_booking_id
    FOR UPDATE;

    IF current_status <> 'draft' THEN
        RAISE EXCEPTION 'Подтвердить можно только черновик брони' USING ERRCODE = '22023';
    END IF;

    DELETE FROM hotel_booking.booking_guests WHERE booking_id = p_booking_id;
    INSERT INTO hotel_booking.booking_guests (booking_id, guest_id)
    SELECT p_booking_id, guest_id FROM unnest(p_guest_ids) AS guests(guest_id);

    UPDATE hotel_booking.bookings b
    SET status = 'confirmed', agreed_nightly_rate = r.nightly_rate
    FROM hotel_booking.rooms r
    WHERE b.booking_id = p_booking_id AND b.room_id = r.room_id;
END;
$$;

CREATE FUNCTION hotel_booking.check_in_booking(
    p_booking_id integer, p_amount numeric, p_checked_in_at timestamptz DEFAULT CURRENT_TIMESTAMP
)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    booking hotel_booking.bookings%ROWTYPE;
    arrival_date date;
BEGIN
    SELECT * INTO STRICT booking
    FROM hotel_booking.bookings
    WHERE booking_id = p_booking_id
    FOR UPDATE;

    IF booking.status <> 'confirmed' THEN
        RAISE EXCEPTION 'Заселение возможно только по подтверждённой брони' USING ERRCODE = '22023';
    END IF;

    arrival_date := (p_checked_in_at AT TIME ZONE 'Europe/Moscow')::date;
    IF arrival_date IS NULL OR arrival_date < booking.check_in_date OR arrival_date >= booking.check_out_date THEN
        RAISE EXCEPTION 'Дата заселения должна приходиться на период бронирования' USING ERRCODE = '22023';
    END IF;

    INSERT INTO hotel_booking.stays (booking_id, checked_in_at)
    VALUES (p_booking_id, p_checked_in_at);

    INSERT INTO hotel_booking.payments (booking_id, amount, paid_at)
    VALUES (p_booking_id, p_amount, p_checked_in_at);

    UPDATE hotel_booking.bookings SET status = 'checked_in' WHERE booking_id = p_booking_id;
END;
$$;

CREATE FUNCTION hotel_booking.check_out_booking(
    p_booking_id integer, p_checked_out_at timestamptz DEFAULT CURRENT_TIMESTAMP
)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE hotel_booking.bookings
    SET status = 'completed'
    WHERE booking_id = p_booking_id AND status = 'checked_in';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Выезд возможен только после заселения' USING ERRCODE = '22023';
    END IF;

    UPDATE hotel_booking.stays
    SET checked_out_at = p_checked_out_at
    WHERE booking_id = p_booking_id AND checked_out_at IS NULL
          AND isfinite(p_checked_out_at);

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Для выезда нужно открытое проживание и время выезда' USING ERRCODE = '22023';
    END IF;
END;
$$;

CREATE FUNCTION hotel_booking.cancel_booking(p_booking_id integer)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE hotel_booking.bookings
    SET status = 'cancelled'
    WHERE booking_id = p_booking_id AND status IN ('draft', 'confirmed');

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Отменить можно черновик или подтверждённую бронь до заселения'
            USING ERRCODE = '22023';
    END IF;
END;
$$;

COMMIT;
