SELECT d.booking_id, d.hotel_name, d.room_number, d.check_in_date, d.check_out_date,
       d.status, d.booking_total, p.amount AS amount_paid, s.checked_in_at, s.checked_out_at
FROM hotel_booking.booking_guests g
JOIN hotel_booking.v_booking_details d USING (booking_id)
LEFT JOIN hotel_booking.payments p USING (booking_id)
LEFT JOIN hotel_booking.stays s USING (booking_id)
WHERE g.guest_id = %(guest_id)s::integer
  AND d.check_in_date >= %(from_date)s::date
  AND d.check_in_date < %(to_date)s::date
ORDER BY d.check_in_date DESC, d.booking_id DESC;
