BEGIN;

-- Store the room alongside the stay so PostgreSQL can compare intervals in one table.
ALTER TABLE hotel_booking.bookings
    ADD CONSTRAINT bookings_id_room_unique UNIQUE (booking_id, room_id);

ALTER TABLE hotel_booking.stays ADD COLUMN room_id integer;

UPDATE hotel_booking.stays s
SET room_id = b.room_id
FROM hotel_booking.bookings b
WHERE b.booking_id = s.booking_id;

ALTER TABLE hotel_booking.stays
    ALTER COLUMN room_id SET NOT NULL,
    ADD CONSTRAINT stays_booking_room_fk FOREIGN KEY (booking_id, room_id)
        REFERENCES hotel_booking.bookings (booking_id, room_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    ADD CONSTRAINT stays_no_room_overlap EXCLUDE USING gist (
        room_id WITH =,
        tstzrange(checked_in_at, checked_out_at, '[)') WITH &&
    );

CREATE FUNCTION hotel_booking.set_stay_room()
RETURNS trigger LANGUAGE plpgsql
AS $$
BEGIN
    SELECT room_id INTO NEW.room_id
    FROM hotel_booking.bookings
    WHERE booking_id = NEW.booking_id;
    RETURN NEW;
END;
$$;

CREATE TRIGGER stays_set_room
BEFORE INSERT ON hotel_booking.stays
FOR EACH ROW EXECUTE FUNCTION hotel_booking.set_stay_room();

REVOKE EXECUTE ON FUNCTION hotel_booking.set_stay_room() FROM PUBLIC;

COMMIT;
