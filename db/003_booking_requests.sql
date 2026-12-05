BEGIN;

ALTER TABLE hotel_booking.bookings
    ADD COLUMN special_requests text,
    ADD CONSTRAINT bookings_nonempty_requests CHECK (btrim(special_requests) <> '');

COMMIT;
