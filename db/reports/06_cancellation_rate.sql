SELECT h.hotel_id, h.name AS hotel, count(b.booking_id) AS total_bookings,
       count(b.booking_id) FILTER (WHERE b.status = 'cancelled') AS cancelled_bookings,
       round(100.0 * count(b.booking_id) FILTER (WHERE b.status = 'cancelled')
             / nullif(count(b.booking_id), 0), 2) AS cancellation_pct
FROM hotel_booking.hotels h
LEFT JOIN hotel_booking.rooms r USING (hotel_id)
LEFT JOIN hotel_booking.bookings b
    ON b.room_id = r.room_id
   AND b.check_in_date >= %(from_date)s::date
   AND b.check_in_date < %(to_date)s::date
   AND b.status <> 'draft'
WHERE h.city = %(city)s
GROUP BY h.hotel_id, h.name
ORDER BY cancellation_pct DESC NULLS LAST, h.name, h.hotel_id;
