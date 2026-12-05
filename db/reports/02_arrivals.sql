SELECT d.booking_id, d.room_number, d.check_in_date, d.check_out_date, d.status,
       (SELECT count(*) FROM hotel_booking.booking_guests g WHERE g.booking_id = d.booking_id) AS guest_count
FROM hotel_booking.v_booking_details d
WHERE d.hotel_id = %(hotel_id)s::integer
  AND d.check_in_date = %(arrival_date)s::date
  AND d.status IN ('confirmed', 'checked_in')
ORDER BY d.room_number, d.booking_id;
