BEGIN;

CREATE SCHEMA hotel_booking;
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;

CREATE TABLE hotel_booking.hotels (
    hotel_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (btrim(name) <> ''),
    city text NOT NULL CHECK (btrim(city) <> ''),
    address text NOT NULL CHECK (btrim(address) <> ''),
    CONSTRAINT hotels_unique_location UNIQUE (city, address, name)
);

CREATE TABLE hotel_booking.room_types (
    room_type_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (btrim(name) <> ''),
    max_guests smallint NOT NULL CHECK (max_guests > 0)
);

CREATE TABLE hotel_booking.rooms (
    room_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hotel_id integer NOT NULL
        REFERENCES hotel_booking.hotels (hotel_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    room_type_id integer NOT NULL
        REFERENCES hotel_booking.room_types (room_type_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    room_number text NOT NULL CHECK (btrim(room_number) <> ''),
    nightly_rate numeric(10, 2) NOT NULL,
    CONSTRAINT rooms_unique_number UNIQUE (hotel_id, room_number),
    CONSTRAINT rooms_valid_rate CHECK (nightly_rate > 0 AND nightly_rate <> 'NaN'::numeric)
);

CREATE TABLE hotel_booking.guests (
    guest_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    first_name text NOT NULL CHECK (btrim(first_name) <> ''),
    last_name text NOT NULL CHECK (btrim(last_name) <> ''),
    phone text CHECK (btrim(phone) <> ''),
    email text CHECK (btrim(email) <> '')
);

CREATE TABLE hotel_booking.bookings (
    booking_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    room_id integer NOT NULL
        REFERENCES hotel_booking.rooms (room_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    check_in_date date NOT NULL,
    check_out_date date NOT NULL,
    status text NOT NULL DEFAULT 'draft',
    agreed_nightly_rate numeric(10, 2) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT bookings_valid_dates CHECK (
        isfinite(check_in_date) AND isfinite(check_out_date) AND check_in_date < check_out_date
    ),
    CONSTRAINT bookings_valid_status CHECK (
        status IN ('draft', 'confirmed', 'checked_in', 'completed', 'cancelled')
    ),
    CONSTRAINT bookings_valid_rate CHECK (
        agreed_nightly_rate > 0 AND agreed_nightly_rate <> 'NaN'::numeric
    ),
    -- Check-out day is available for the next arrival.
    CONSTRAINT bookings_no_room_overlap EXCLUDE USING gist (
        room_id WITH =,
        daterange(check_in_date, check_out_date, '[)') WITH &&
    ) WHERE (status IN ('confirmed', 'checked_in', 'completed'))
);

CREATE TABLE hotel_booking.booking_guests (
    booking_id integer NOT NULL
        REFERENCES hotel_booking.bookings (booking_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    guest_id integer NOT NULL
        REFERENCES hotel_booking.guests (guest_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    PRIMARY KEY (booking_id, guest_id)
);

CREATE TABLE hotel_booking.payments (
    booking_id integer PRIMARY KEY
        REFERENCES hotel_booking.bookings (booking_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    amount numeric(20, 2) NOT NULL,
    paid_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT payments_valid_amount CHECK (amount > 0 AND amount <> 'NaN'::numeric)
);

CREATE TABLE hotel_booking.stays (
    booking_id integer PRIMARY KEY
        REFERENCES hotel_booking.bookings (booking_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    checked_in_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    checked_out_at timestamptz,
    CONSTRAINT stays_valid_checkout CHECK (
        checked_out_at IS NULL OR checked_out_at > checked_in_at
    )
);

COMMIT;
