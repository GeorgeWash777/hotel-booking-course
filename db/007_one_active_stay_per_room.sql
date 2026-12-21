BEGIN;

-- A room stays occupied until check-out, even after the planned departure date.
CREATE UNIQUE INDEX bookings_one_checked_in_per_room_idx
    ON hotel_booking.bookings (room_id)
    WHERE status = 'checked_in';

COMMIT;
