WITH monthly_totals AS (
    SELECT h.city, h.hotel_id, h.name AS hotel, m.payment_month, m.payment_count, m.revenue
    FROM hotel_booking.mv_monthly_revenue m
    JOIN hotel_booking.hotels h USING (hotel_id)
    WHERE m.payment_month = %(month)s::date
), ranked AS (
    SELECT *, rank() OVER (PARTITION BY city ORDER BY revenue DESC) AS position
    FROM monthly_totals
)
SELECT city, hotel_id, hotel, payment_month, payment_count, revenue, position
FROM ranked
ORDER BY city, position, hotel, hotel_id;
