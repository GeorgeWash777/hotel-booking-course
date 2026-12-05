CREATE INDEX bookings_arrivals_date_room_idx
    ON hotel_booking.bookings (check_in_date, room_id)
    WHERE status IN ('confirmed', 'checked_in');

CREATE INDEX booking_guests_guest_booking_idx
    ON hotel_booking.booking_guests (guest_id, booking_id);

CREATE INDEX bookings_open_checkout_date_idx
    ON hotel_booking.bookings (check_out_date)
    WHERE status = 'checked_in';
