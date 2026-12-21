SELECT r.room_id, h.name AS hotel, r.room_number, t.name AS room_type,
       t.max_guests, r.nightly_rate, active.check_out_date AS active_stay_checkout_date
FROM hotel_booking.rooms r
JOIN hotel_booking.hotels h USING (hotel_id)
JOIN hotel_booking.room_types t USING (room_type_id)
LEFT JOIN hotel_booking.bookings active ON active.room_id = r.room_id AND active.status = 'checked_in'
WHERE h.city = %(city)s
  AND t.max_guests >= %(guests)s::integer
  AND (
      active.booking_id IS NULL
      OR (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date < %(check_in)s::date
      OR (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date >= %(check_out)s::date
  )
  AND NOT EXISTS (
      SELECT 1
      FROM hotel_booking.bookings b
      WHERE b.room_id = r.room_id
        AND b.status IN ('confirmed', 'checked_in', 'completed')
        AND daterange(b.check_in_date, b.check_out_date, '[)')
            && daterange(%(check_in)s::date, %(check_out)s::date, '[)')
  )
ORDER BY r.nightly_rate, h.name, r.room_number, r.room_id;
