WITH months AS (
    SELECT month_start::date AS month_start, (month_start + interval '1 month')::date AS month_end
    FROM generate_series(
        %(from_month)s::date::timestamp, %(to_month)s::date - interval '1 month', interval '1 month'
    ) AS series(month_start)
), room_counts AS (
    SELECT r.hotel_id, count(*) AS room_count
    FROM hotel_booking.rooms r
    JOIN hotel_booking.hotels h USING (hotel_id)
    WHERE h.city = %(city)s
    GROUP BY r.hotel_id
), booked_nights AS (
    SELECT m.month_start, r.hotel_id,
           sum(least(b.check_out_date, m.month_end) - greatest(b.check_in_date, m.month_start)) AS nights
    FROM months m
    JOIN hotel_booking.bookings b
      ON b.check_in_date < m.month_end AND b.check_out_date > m.month_start
     AND b.status IN ('confirmed', 'checked_in', 'completed')
    JOIN hotel_booking.rooms r USING (room_id)
    JOIN room_counts rc USING (hotel_id)
    GROUP BY m.month_start, r.hotel_id
), occupancy AS (
    SELECT h.hotel_id, h.name AS hotel, m.month_start,
           coalesce(bn.nights, 0) AS booked_nights,
           rc.room_count * (m.month_end - m.month_start) AS possible_nights,
           round(100.0 * coalesce(bn.nights, 0)
                 / (rc.room_count * (m.month_end - m.month_start)), 2) AS occupancy_pct
    FROM months m
    CROSS JOIN room_counts rc
    JOIN hotel_booking.hotels h USING (hotel_id)
    LEFT JOIN booked_nights bn ON bn.hotel_id = rc.hotel_id AND bn.month_start = m.month_start
)
SELECT hotel_id, hotel, month_start, booked_nights, possible_nights, occupancy_pct,
       occupancy_pct - lag(occupancy_pct) OVER (PARTITION BY hotel_id ORDER BY month_start) AS change_pp
FROM occupancy
ORDER BY hotel, hotel_id, month_start;
