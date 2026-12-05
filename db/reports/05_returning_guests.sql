SELECT g.guest_id, g.last_name, g.first_name, count(*) AS completed_stays
FROM hotel_booking.guests g
JOIN hotel_booking.booking_guests bg USING (guest_id)
WHERE EXISTS (
    SELECT 1
    FROM hotel_booking.stays s
    WHERE s.booking_id = bg.booking_id
      AND s.checked_out_at IS NOT NULL
      AND s.checked_in_at >= (%(from_date)s::date::timestamp AT TIME ZONE 'Europe/Moscow')
      AND s.checked_in_at < (%(to_date)s::date::timestamp AT TIME ZONE 'Europe/Moscow')
)
GROUP BY g.guest_id, g.last_name, g.first_name
HAVING count(*) >= %(min_stays)s::integer
ORDER BY completed_stays DESC, g.last_name, g.first_name, g.guest_id;
