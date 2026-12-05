BEGIN;

SET LOCAL client_encoding TO 'UTF8';
SET LOCAL search_path TO hotel_booking, public;

DO $$
BEGIN
    IF EXISTS (SELECT FROM hotels) OR EXISTS (SELECT FROM room_types) OR EXISTS (SELECT FROM guests) THEN
        RAISE EXCEPTION 'Генератор рассчитан на отдельную пустую базу';
    END IF;
END;
$$;

INSERT INTO hotels (name, city, address) VALUES
    ('Садовое кольцо', 'Москва', 'Садовая улица, 4'),
    ('Чистые пруды', 'Москва', 'Покровка, 17'),
    ('Воробьёвы горы', 'Москва', 'Ленинский проспект, 35'),
    ('На Неве', 'Санкт-Петербург', 'Литейный проспект, 12'),
    ('Белые ночи', 'Санкт-Петербург', 'Невский проспект, 42'),
    ('Мойка', 'Санкт-Петербург', 'Набережная Мойки, 18'),
    ('У Кремля', 'Казань', 'Кремлёвская улица, 9'),
    ('Озеро Кабан', 'Казань', 'Улица Татарстан, 14'),
    ('Волжская', 'Нижний Новгород', 'Ильинская улица, 25'),
    ('Окский берег', 'Нижний Новгород', 'Рождественская улица, 30');

INSERT INTO room_types (name, max_guests) VALUES
    ('Одноместный', 1), ('Двухместный', 2), ('Семейный', 4);

INSERT INTO rooms (hotel_id, room_type_id, room_number, nightly_rate)
SELECT h.hotel_id, t.room_type_id, (100 + n)::text,
       2500 + t.max_guests * 750 + n * 50 + CASE WHEN h.city = 'Москва' THEN 500 ELSE 0 END
FROM hotels h
CROSS JOIN generate_series(1, 20) numbers(n)
JOIN room_types t ON t.max_guests = CASE WHEN n <= 6 THEN 1 WHEN n <= 16 THEN 2 ELSE 4 END
ORDER BY h.hotel_id, n;

INSERT INTO guests (first_name, last_name, email)
SELECT names.first_names[1 + (n - 1) % cardinality(names.first_names)],
       names.last_names[1 + (n - 1) / cardinality(names.first_names) % cardinality(names.last_names)],
       'guest' || n || '@example.test'
FROM generate_series(1, greatest(200, :booking_count::integer / 3)) numbers(n)
CROSS JOIN (VALUES (
    ARRAY['Александр', 'Мария', 'Артём', 'Анна', 'Илья', 'Елена', 'Дмитрий', 'Ольга', 'Иван', 'Софья'],
    ARRAY['Ким', 'Волк', 'Белых', 'Рудых', 'Чёрных', 'Ли', 'Долгих', 'Дуб', 'Кравец', 'Шевченко']
)) names(first_names, last_names)
ORDER BY n;

-- Each room gets a separate series of non-overlapping date intervals.
WITH numbered_rooms AS (
    SELECT room_id, nightly_rate, row_number() OVER (ORDER BY room_id) AS room_index
    FROM rooms
), date_slots AS (
    SELECT r.room_id, r.nightly_rate, n,
           :'seed_date'::date
               + (((n - 1) / 200 - :booking_count::integer / 400) * :slot_days::integer)
               + (r.room_index % 9)::integer - 4 AS check_in_date
    FROM generate_series(1, :booking_count::integer) numbers(n)
    JOIN numbered_rooms r ON r.room_index = 1 + (n - 1) % 200
), periods AS (
    SELECT *, check_in_date + 1 + n % 3 AS check_out_date
    FROM date_slots
)
INSERT INTO bookings (room_id, check_in_date, check_out_date, status, agreed_nightly_rate, created_at)
SELECT room_id, check_in_date, check_out_date,
       CASE
           WHEN n % 13 = 0 THEN 'cancelled'
           WHEN n % 17 = 0 THEN 'draft'
           WHEN check_out_date <= :'seed_date'::date
                AND NOT (check_out_date >= :'seed_date'::date - 3 AND n % 21 = 0) THEN 'completed'
           WHEN check_in_date <= :'seed_date'::date THEN 'checked_in'
           ELSE 'confirmed'
       END,
       nightly_rate - CASE WHEN check_in_date < :'seed_date'::date THEN 150 ELSE 0 END,
       (check_in_date - (n % 20 + 1) + time '12:00') AT TIME ZONE 'Europe/Moscow'
FROM periods
ORDER BY n;

WITH numbered_guests AS (
    SELECT guest_id, row_number() OVER (ORDER BY guest_id) AS guest_index
    FROM guests
), numbered_bookings AS (
    SELECT booking_id, room_id, row_number() OVER (ORDER BY booking_id) AS booking_index
    FROM bookings
)
INSERT INTO booking_guests (booking_id, guest_id)
SELECT b.booking_id, g.guest_id
FROM numbered_bookings b
JOIN rooms r USING (room_id)
JOIN room_types t USING (room_type_id)
CROSS JOIN LATERAL generate_series(0, CASE WHEN t.max_guests > 1 AND b.booking_index % 2 = 0 THEN 1 ELSE 0 END) offsets(n)
JOIN numbered_guests g ON g.guest_index = 1 + (b.booking_index + offsets.n) % (SELECT count(*) FROM guests);

INSERT INTO stays (booking_id, checked_in_at, checked_out_at)
SELECT booking_id,
       (check_in_date + time '14:00') AT TIME ZONE 'Europe/Moscow',
       CASE WHEN status = 'completed' THEN
           (check_out_date + time '11:00') AT TIME ZONE 'Europe/Moscow'
       END
FROM bookings
WHERE status IN ('checked_in', 'completed');

INSERT INTO payments (booking_id, amount, paid_at)
SELECT b.booking_id, (b.check_out_date - b.check_in_date) * b.agreed_nightly_rate, s.checked_in_at
FROM bookings b
JOIN stays s USING (booking_id);

COMMIT;

SELECT (SELECT count(*) FROM hotel_booking.bookings) AS bookings,
       (SELECT count(*) FROM hotel_booking.booking_guests) AS booking_guests,
       (SELECT count(*) FROM hotel_booking.payments) AS payments,
       (SELECT count(*) FROM hotel_booking.stays) AS stays;
