SELECT d.booking_id, d.hotel_name, d.room_number, d.check_out_date,
       s.checked_in_at, %(as_of)s::date - d.check_out_date AS days_overdue
FROM hotel_booking.v_booking_details d
JOIN hotel_booking.stays s USING (booking_id)
WHERE d.status = 'checked_in'
  AND s.checked_out_at IS NULL
  AND d.check_out_date < %(as_of)s::date
ORDER BY d.check_out_date, d.booking_id;
