BEGIN;

CREATE VIEW hotel_booking.v_booking_details AS
SELECT b.booking_id, r.room_id, r.room_number, t.name AS room_type,
       h.hotel_id, h.name AS hotel_name, h.city,
       b.check_in_date, b.check_out_date, b.status, b.agreed_nightly_rate,
       (b.check_out_date - b.check_in_date) * b.agreed_nightly_rate AS booking_total
FROM hotel_booking.bookings b
JOIN hotel_booking.rooms r USING (room_id)
JOIN hotel_booking.room_types t USING (room_type_id)
JOIN hotel_booking.hotels h USING (hotel_id);

CREATE VIEW hotel_booking.v_paid_receipts AS
SELECT p.booking_id, r.hotel_id, p.amount, p.paid_at,
       date_trunc('month', p.paid_at AT TIME ZONE 'Europe/Moscow')::date AS payment_month
FROM hotel_booking.payments p
JOIN hotel_booking.bookings b USING (booking_id)
JOIN hotel_booking.rooms r USING (room_id);

CREATE MATERIALIZED VIEW hotel_booking.mv_monthly_revenue AS
SELECT hotel_id, payment_month, count(*) AS payment_count, sum(amount) AS revenue
FROM hotel_booking.v_paid_receipts
GROUP BY hotel_id, payment_month;

COMMIT;
