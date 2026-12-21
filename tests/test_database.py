from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as clock_time, timedelta
from decimal import Decimal
import os
from pathlib import Path
import secrets
import time
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
from psycopg import conninfo, sql
import pytest

from scripts.import_rooms import import_rooms
from scripts.run_report import load_report
from hotel_app import create_app
from hotel_app.web import MOSCOW


ROOT = Path(__file__).resolve().parents[1]
ARRIVAL = datetime.fromisoformat("2026-12-10T14:00:00+03:00")
DEPARTURE = datetime.fromisoformat("2026-12-12T11:00:00+03:00")


def insert_id(connection, query, values):
    return connection.execute(query, values).fetchone()[0]


def create_draft(connection, room):
    return insert_id(
        connection,
        """INSERT INTO hotel_booking.bookings (room_id, check_in_date, check_out_date, agreed_nightly_rate)
           VALUES (%s, DATE '2026-12-10', DATE '2026-12-12', 5000) RETURNING booking_id""",
        (room,),
    )


def prepare_booking(connection, label, capacity=2):
    hotel = insert_id(
        connection, "INSERT INTO hotel_booking.hotels (name, city, address) VALUES (%s, 'Москва', %s) RETURNING hotel_id",
        (label, label),
    )
    category = insert_id(
        connection, "INSERT INTO hotel_booking.room_types (name, max_guests) VALUES (%s, %s) RETURNING room_type_id",
        (label, capacity),
    )
    room = insert_id(
        connection, """INSERT INTO hotel_booking.rooms (hotel_id, room_type_id, room_number, nightly_rate)
                       VALUES (%s, %s, '101', 5000) RETURNING room_id""",
        (hotel, category),
    )
    guests = [
        insert_id(connection, "INSERT INTO hotel_booking.guests (first_name, last_name) VALUES (%s, 'Тестов') RETURNING guest_id", (name,))
        for name in ("Анна", "Артём")
    ]
    return hotel, category, room, create_draft(connection, room), guests


@pytest.fixture(scope="module")
def test_database():
    admin_dsn = os.getenv("HOTEL_TEST_DSN")
    if not admin_dsn:
        pytest.skip("Set HOTEL_TEST_DSN for a PostgreSQL role with CREATEDB")

    database_name = f"hotel_test_{uuid4().hex}"
    identifier = sql.Identifier(database_name)
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            dsn = conninfo.make_conninfo(admin_dsn, dbname=database_name)
            with psycopg.connect(dsn, autocommit=True) as connection:
                for script in ("001_schema.sql", "002_operations.sql"):
                    connection.execute((ROOT / "db" / script).read_text(encoding="utf-8"))
                _, _, room, existing_booking, guests = prepare_booking(connection, "Миграция")
                completed_booking = create_draft(connection, room)
                connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (completed_booking, guests[:1]))
                connection.execute("SELECT hotel_booking.check_in_booking(%s, 10000, %s)", (completed_booking, ARRIVAL))
                connection.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (completed_booking, DEPARTURE))
                for script in (
                    "003_booking_requests.sql", "004_report_views.sql",
                    "007_one_active_stay_per_room.sql", "008_actual_stay_intervals.sql",
                ):
                    connection.execute((ROOT / "db" / script).read_text(encoding="utf-8"))

            yield dsn, existing_booking, room
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


def state(connection, booking):
    return connection.execute(
        """SELECT b.status,
                  (SELECT count(*) FROM hotel_booking.booking_guests g WHERE g.booking_id = b.booking_id),
                  (SELECT count(*) FROM hotel_booking.stays s WHERE s.booking_id = b.booking_id),
                  (SELECT count(*) FROM hotel_booking.payments p WHERE p.booking_id = b.booking_id),
                  (SELECT count(*) FROM hotel_booking.audit_log a WHERE a.booking_id = b.booking_id)
           FROM hotel_booking.bookings b WHERE b.booking_id = %s""",
        (booking,),
    ).fetchone()


def test_migration_preserves_existing_booking(test_database):
    dsn, booking, room = test_database
    with psycopg.connect(dsn, autocommit=True) as connection:
        result = connection.execute(
            """SELECT room_id, agreed_nightly_rate, special_requests
               FROM hotel_booking.bookings WHERE booking_id = %s""",
            (booking,),
        ).fetchone()
        assert result == (room, Decimal("5000.00"), None)
        assert connection.execute(
            """SELECT s.room_id, s.checked_in_at, s.checked_out_at
               FROM hotel_booking.stays s JOIN hotel_booking.bookings b USING (booking_id)
               WHERE b.room_id = %s""",
            (room,),
        ).fetchall() == [(room, ARRIVAL, DEPARTURE)]
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "UPDATE hotel_booking.bookings SET special_requests = '  ' WHERE booking_id = %s",
                (booking,),
            )


def test_lifecycle_and_audit(test_database):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as connection:
        _, _, _, booking, guests = prepare_booking(connection, "Заезд и выезд")
        connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, guests))
        assert state(connection, booking) == ("confirmed", 2, 0, 0, 2)

        with pytest.raises(psycopg.errors.CheckViolation) as payment_error:
            connection.execute("SELECT hotel_booking.check_in_booking(%s, %s, %s)", (booking, 9999, ARRIVAL))
        assert payment_error.value.diag.constraint_name == "booking_payment_amount"
        assert state(connection, booking) == ("confirmed", 2, 0, 0, 2)

        connection.execute("SELECT hotel_booking.check_in_booking(%s, %s, %s)", (booking, 10000, ARRIVAL))
        assert state(connection, booking) == ("checked_in", 2, 1, 1, 4)
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (booking, ARRIVAL))
        assert state(connection, booking) == ("checked_in", 2, 1, 1, 4)
        connection.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (booking, DEPARTURE))
        assert state(connection, booking) == ("completed", 2, 1, 1, 5)

        audit = connection.execute(
            """SELECT entity, operation, old_row->>'status', new_row->>'status', new_row->>'amount', changed_at
               FROM hotel_booking.audit_log WHERE booking_id = %s ORDER BY audit_id""",
            (booking,),
        ).fetchall()
        assert [row[:5] for row in audit] == [
            ("bookings", "INSERT", None, "draft", None),
            ("bookings", "UPDATE", "draft", "confirmed", None),
            ("payments", "INSERT", None, None, "10000.00"),
            ("bookings", "UPDATE", "confirmed", "checked_in", None),
            ("bookings", "UPDATE", "checked_in", "completed", None),
        ]
        assert all(row[5] is not None for row in audit)


def test_guest_capacity_rolls_back_confirmation(test_database):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as connection:
        _, _, room, booking, guests = prepare_booking(connection, "Одноместный номер", capacity=1)
        connection.execute(
            "INSERT INTO hotel_booking.booking_guests (booking_id, guest_id) VALUES (%s, %s)",
            (booking, guests[0]),
        )
        with pytest.raises(psycopg.errors.CheckViolation) as violation:
            connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, guests[::-1]))
        assert violation.value.diag.constraint_name == "booking_guest_capacity"
        assert state(connection, booking) == ("draft", 1, 0, 0, 1)
        original_guest = connection.execute(
            "SELECT guest_id FROM hotel_booking.booking_guests WHERE booking_id = %s", (booking,),
        ).fetchone()
        assert original_guest == (guests[0],)
        connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, guests[:1]))
        connection.execute("SELECT hotel_booking.cancel_booking(%s)", (booking,))
        next_booking = create_draft(connection, room)
        connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (next_booking, guests[:1]))
        assert state(connection, next_booking)[0] == "confirmed"


def wait_for_lock(observer, pid, future):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        event = observer.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (pid,)).fetchone()
        if event == ("Lock",):
            return
        if future.done():
            future.result()
            pytest.fail("Second operation finished before the first transaction was released")
        time.sleep(0.03)
    pytest.fail("Second operation did not wait for a lock")


@pytest.mark.parametrize("first_commits", [True, False], ids=["commit", "rollback"])
def test_concurrent_confirmation(test_database, first_commits):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as observer:
        _, _, room, first_booking, guests = prepare_booking(observer, f"Конкурентная бронь {first_commits}")
        second_booking = create_draft(observer, room)

        with psycopg.connect(dsn) as first, psycopg.connect(dsn, autocommit=True) as second:
            first.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (first_booking, guests[:1]))
            second.execute("SET statement_timeout = '10s'")
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(
                    second.execute, "SELECT hotel_booking.confirm_booking(%s, %s)", (second_booking, guests[1:]),
                )
                try:
                    wait_for_lock(observer, second.info.backend_pid, future)
                    if first_commits:
                        first.commit()
                        with pytest.raises(psycopg.errors.ExclusionViolation) as conflict:
                            future.result(timeout=5)
                        assert conflict.value.diag.constraint_name == "bookings_no_room_overlap"
                        winner, loser = first_booking, second_booking
                    else:
                        first.rollback()
                        future.result(timeout=5)
                        winner, loser = second_booking, first_booking
                finally:
                    first.rollback()

        assert state(observer, winner) == ("confirmed", 1, 0, 0, 2)
        assert state(observer, loser) == ("draft", 0, 0, 0, 1)


@pytest.mark.parametrize("first_commits", [True, False], ids=["commit", "rollback"])
def test_concurrent_check_in_for_adjacent_bookings(test_database, first_commits):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as observer:
        _, _, room, first_booking, guests = prepare_booking(observer, f"Два заселения {first_commits}")
        second_booking = insert_id(
            observer,
            """INSERT INTO hotel_booking.bookings (room_id, check_in_date, check_out_date, agreed_nightly_rate)
               VALUES (%s, DATE '2026-12-12', DATE '2026-12-14', 5000) RETURNING booking_id""",
            (room,),
        )
        observer.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (first_booking, guests[:1]))
        observer.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (second_booking, guests[1:]))
        next_arrival = datetime.fromisoformat("2026-12-12T14:00:00+03:00")
        check_in = "SELECT hotel_booking.check_in_booking(%s, 10000, %s)"

        with psycopg.connect(dsn) as first, psycopg.connect(dsn, autocommit=True) as second:
            first.execute(check_in, (first_booking, ARRIVAL))
            second.execute("SET statement_timeout = '10s'")
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(second.execute, check_in, (second_booking, next_arrival))
                try:
                    wait_for_lock(observer, second.info.backend_pid, future)
                    if first_commits:
                        first.commit()
                        with pytest.raises(psycopg.errors.ExclusionViolation) as conflict:
                            future.result(timeout=5)
                        assert conflict.value.diag.constraint_name == "stays_no_room_overlap"
                    else:
                        first.rollback()
                        future.result(timeout=5)
                finally:
                    first.rollback()

        if first_commits:
            assert state(observer, first_booking) == ("checked_in", 1, 1, 1, 4)
            assert state(observer, second_booking) == ("confirmed", 1, 0, 0, 2)
            late_departure = next_arrival.replace(hour=18)
            observer.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (first_booking, late_departure))
            with pytest.raises(psycopg.errors.ExclusionViolation) as conflict:
                observer.execute(check_in, (second_booking, next_arrival))
            assert conflict.value.diag.constraint_name == "stays_no_room_overlap"
            assert state(observer, second_booking) == ("confirmed", 1, 0, 0, 2)
            observer.execute(check_in, (second_booking, late_departure))
            assert state(observer, second_booking) == ("checked_in", 1, 1, 1, 4)
        else:
            assert state(observer, first_booking) == ("confirmed", 1, 0, 0, 2)
            assert state(observer, second_booking) == ("checked_in", 1, 1, 1, 4)

        observer.execute(
            "SELECT hotel_booking.check_out_booking(%s, %s)",
            (second_booking, datetime.fromisoformat("2026-12-14T11:00:00+03:00")),
        )


def test_csv_import_rolls_back_entire_file(test_database, tmp_path):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as connection:
        hotel, category, _, _, _ = prepare_booking(connection, "Импорт")
        path = tmp_path / "rooms.csv"
        header = "hotel_id,room_type_id,room_number,nightly_rate\n"
        valid = f"{hotel},{category},201,4100.50\n"
        path.write_text(header + valid + f"{hotel},{category},101,4700\n", encoding="utf-8")
        with pytest.raises(ValueError, match="Строка 3"):
            import_rooms(connection, path)
        count = connection.execute("SELECT count(*) FROM hotel_booking.rooms WHERE hotel_id = %s", (hotel,)).fetchone()
        assert count == (1,)

        path.write_text(header + valid, encoding="utf-8")
        assert import_rooms(connection, path) == 1
        rate = connection.execute(
            "SELECT nightly_rate FROM hotel_booking.rooms WHERE hotel_id = %s AND room_number = '201'", (hotel,),
        ).fetchone()
        assert rate == (Decimal("4100.50"),)


@pytest.fixture(scope="module")
def report_data(test_database):
    dsn, _, _ = test_database
    with psycopg.connect(dsn, autocommit=True) as connection:
        hotel, category, room, _, guests = prepare_booking(connection, "Отель А")
        other_hotel, _, other_room, _, other_guests = prepare_booking(connection, "Отель Б")
        empty_hotel, _, empty_room, _, _ = prepare_booking(connection, "Отель В")
        connection.execute(
            "UPDATE hotel_booking.hotels SET city = 'Контрольный город' WHERE hotel_id = ANY(%s)",
            ([hotel, other_hotel, empty_hotel],),
        )
        second_room = insert_id(
            connection,
            """INSERT INTO hotel_booking.rooms (hotel_id, room_type_id, room_number, nightly_rate)
               VALUES (%s, %s, '102', 5000) RETURNING room_id""",
            (hotel, category),
        )

        def reserve(room_id, guest, start, end):
            booking = insert_id(
                connection,
                """INSERT INTO hotel_booking.bookings (room_id, check_in_date, check_out_date, agreed_nightly_rate)
                   VALUES (%s, %s, %s, 5000) RETURNING booking_id""",
                (room_id, start, end),
            )
            connection.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, [guest]))
            return booking

        def arrive(booking, start, amount):
            moment = datetime.fromisoformat(f"{start}T14:00:00+03:00")
            connection.execute("SELECT hotel_booking.check_in_booking(%s, %s, %s)", (booking, amount, moment))

        def depart(booking, end):
            moment = datetime.fromisoformat(f"{end}T11:00:00+03:00")
            connection.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (booking, moment))

        early = reserve(room, guests[0], "2030-07-10", "2030-07-12")
        arrive(early, "2030-07-10", 10000)
        depart(early, "2030-07-12")
        cross_month = reserve(room, guests[0], "2030-07-30", "2030-08-02")
        arrive(cross_month, "2030-07-30", 15000)
        depart(cross_month, "2030-08-02")
        overdue = reserve(second_room, guests[1], "2030-07-02", "2030-07-04")
        arrive(overdue, "2030-07-02", 10000)
        arrival = reserve(second_room, guests[0], "2030-07-30", "2030-08-01")
        cancelled = reserve(second_room, guests[0], "2030-07-18", "2030-07-19")
        connection.execute("SELECT hotel_booking.cancel_booking(%s)", (cancelled,))
        other_stay = reserve(other_room, other_guests[0], "2030-07-04", "2030-07-05")
        arrive(other_stay, "2030-07-04", 5000)
        depart(other_stay, "2030-07-05")

        yield {
            "connection": connection,
            "hotel": hotel,
            "other_hotel": other_hotel,
            "empty_hotel": empty_hotel,
            "available_rooms": {second_room, other_room, empty_room},
            "guest": guests[0],
            "cross_month": cross_month,
            "early": early,
            "overdue": overdue,
            "arrival": arrival,
            "cancelled": cancelled,
        }


def report_rows(data, name, **parameters):
    return data["connection"].execute(load_report(name), parameters).fetchall()


def test_available_rooms_and_arrivals(report_data):
    rows = report_rows(
        report_data, "01_available_rooms", city="Контрольный город", guests=2,
        check_in="2030-08-01", check_out="2030-08-02",
    )
    assert {row[0] for row in rows} == report_data["available_rooms"]
    assert report_rows(report_data, "02_arrivals", hotel_id=report_data["hotel"], arrival_date="2030-07-30") == [
        (report_data["arrival"], "102", date(2030, 7, 30), date(2030, 8, 1), "confirmed", 1),
    ]


def test_history_overdue_and_returning_guests(report_data):
    dates = {"from_date": "2030-07-01", "to_date": "2030-08-01"}
    history = report_rows(report_data, "03_guest_history", guest_id=report_data["guest"], **dates)
    assert {row[0]: row[7] for row in history} == {
        report_data["arrival"]: None, report_data["cancelled"]: None,
        report_data["cross_month"]: Decimal("15000.00"), report_data["early"]: Decimal("10000.00"),
    }

    overdue = report_rows(report_data, "04_overdue_departures", as_of="2030-07-07")
    assert [(row[0], row[-1]) for row in overdue] == [(report_data["overdue"], 3)]

    returning = report_rows(report_data, "05_returning_guests", min_stays=2, **dates)
    assert [(row[0], row[-1]) for row in returning] == [(report_data["guest"], 2)]


def test_cancellations_include_hotels_without_bookings(report_data):
    rows = report_rows(
        report_data, "06_cancellation_rate", city="Контрольный город",
        from_date="2030-07-01", to_date="2030-08-01",
    )
    assert {row[0]: row[2:] for row in rows} == {
        report_data["hotel"]: (5, 1, Decimal("20.00")),
        report_data["other_hotel"]: (1, 0, Decimal("0.00")),
        report_data["empty_hotel"]: (0, 0, None),
    }


def test_monthly_occupancy_splits_nights_at_month_boundary(report_data):
    rows = report_rows(
        report_data, "07_monthly_occupancy", city="Контрольный город",
        from_month="2030-07-01", to_month="2030-09-01",
    )
    target_hotel = [row[2:] for row in rows if row[0] == report_data["hotel"]]
    assert target_hotel == [
        (date(2030, 7, 1), 8, 62, Decimal("12.90"), None),
        (date(2030, 8, 1), 1, 62, Decimal("1.61"), Decimal("-11.29")),
    ]
    empty_hotel = [row[3] for row in rows if row[0] == report_data["empty_hotel"]]
    assert empty_hotel == [0, 0]


def test_revenue_ranking_updates_after_refresh(report_data):
    assert report_rows(report_data, "08_revenue_ranking", month="2030-07-01") == []
    report_data["connection"].execute("REFRESH MATERIALIZED VIEW hotel_booking.mv_monthly_revenue")
    rows = report_rows(report_data, "08_revenue_ranking", month="2030-07-01")
    assert [(row[1], row[4], row[5], row[6]) for row in rows] == [
        (report_data["hotel"], 3, Decimal("35000.00"), 1),
        (report_data["other_hotel"], 1, Decimal("5000.00"), 2),
    ]


@pytest.fixture(scope="module")
def staff_app(test_database):
    dsn, _, _ = test_database
    username = f"hotel_staff_test_{uuid4().hex}"
    password = secrets.token_urlsafe(24)
    with psycopg.connect(dsn, autocommit=True) as admin:
        for script in ("005_report_indexes.sql", "006_app_permissions.sql"):
            admin.execute((ROOT / "db" / script).read_text(encoding="utf-8"))
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE hotel_staff").format(
            sql.Identifier(username), sql.Literal(password),
        ))
        try:
            staff_dsn = conninfo.make_conninfo(dsn, user=username, password=password)
            yield create_app({"TESTING": True, "DATABASE_DSN": staff_dsn}), dsn
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(username)))


def form_post(client, url, values=None, follow=True):
    with client.session_transaction() as session:
        csrf = session["csrf_token"]
    return client.post(url, data={"csrf_token": csrf, **(values or {})}, follow_redirects=follow)


def test_flask_availability_hides_occupied_room_today(staff_app):
    app, dsn = staff_app
    today = datetime.now(MOSCOW).date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    city = "Город для проверки занятости"
    with psycopg.connect(dsn, autocommit=True) as admin:
        hotel, _, _, booking, guests = prepare_booking(admin, "Отель с открытым проживанием")
        admin.execute("UPDATE hotel_booking.hotels SET city = %s WHERE hotel_id = %s", (city, hotel))
        admin.execute(
            """UPDATE hotel_booking.bookings SET check_in_date = %s, check_out_date = %s
               WHERE booking_id = %s""",
            (yesterday, today, booking),
        )
        admin.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, guests[:1]))
        admin.execute("SELECT hotel_booking.check_in_booking(%s, 5000, %s)", (
            booking, datetime.combine(yesterday, clock_time(14), MOSCOW),
        ))

        client = app.test_client()
        search = {"city": city, "guests": 1, "check_in": today.isoformat(), "check_out": tomorrow.isoformat()}
        assert "На эти даты нет свободных номеров" in client.get("/availability", query_string=search).text
        future = {**search, "check_in": tomorrow.isoformat(), "check_out": (tomorrow + timedelta(days=1)).isoformat()}
        page = client.get("/availability", query_string=future).text
        assert "Забронировать" in page and "Не оформлен выезд предыдущих гостей" in page
        admin.execute("SELECT hotel_booking.check_out_booking(%s, %s)", (
            booking, datetime.combine(today, clock_time(11), MOSCOW),
        ))
        assert "Забронировать" in client.get("/availability", query_string=search).text


def test_flask_booking_lifecycle_as_staff(staff_app):
    app, dsn = staff_app
    with psycopg.connect(dsn, autocommit=True) as admin:
        hotel, _, room, _, guests = prepare_booking(admin, "Отель для Flask")
        admin.execute("UPDATE hotel_booking.hotels SET city = 'Тестовый город' WHERE hotel_id = %s", (hotel,))

    client = app.test_client()
    dates = {"check_in": "2032-05-10", "check_out": "2032-05-12"}
    search = client.get("/availability", query_string={"city": "Тестовый город", "guests": 2, **dates})
    assert search.status_code == 200 and "Отель для Flask" in search.text
    page = client.get("/bookings/new", query_string={"room_id": room, **dates})
    assert page.status_code == 200 and "Подтвердить бронь" in page.text

    values = {"room_id": room, **dates, "guest_id": guests, "requests": "Тихий этаж", "action": "confirm"}
    confirmation = form_post(client, "/bookings/new", values, follow=False)
    assert confirmation.status_code == 302
    path = urlparse(confirmation.location).path
    assert "Тихий этаж" in client.get(path).text
    assert "Подтверждена" in client.get(path).text
    assert form_post(client, "/bookings/new", values).status_code == 422

    failed = form_post(client, f"{path}/check-in", {"amount": "9999", "moment": "2032-05-10T14:00"})
    assert "Оплата должна совпасть" in failed.text and "Подтверждена" in failed.text
    arrival = form_post(client, f"{path}/check-in", {"amount": "10000", "moment": "2032-05-10T14:00"})
    assert "Гости заселены" in arrival.text and "10 000,00" in arrival.text
    departure = form_post(client, f"{path}/check-out", {"moment": "2032-05-12T11:00"})
    assert "Выезд оформлен" in departure.text and "Завершена" in departure.text
    filtered = client.get("/bookings", query_string={"hotel_id": hotel, "status": "completed", "sort": "price"})
    assert "Отель для Flask" in filtered.text

    with psycopg.connect(app.config["DATABASE_DSN"], autocommit=True) as staff:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            staff.execute("UPDATE hotel_booking.bookings SET status = 'cancelled'")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            staff.execute("SELECT * FROM hotel_booking.audit_log")


def test_flask_catalog_and_draft_crud(staff_app):
    app, dsn = staff_app
    client = app.test_client()
    assert client.post("/catalog/guests/new", data={"first_name": "Тест"}).status_code == 400
    assert client.get("/catalog/guests/new").status_code == 200
    guest = {"first_name": "Новая", "last_name": "Карточка", "phone": "+70000000000", "email": "user@example.test"}
    assert "Запись сохранена" in form_post(client, "/catalog/guests/new", guest).text
    with psycopg.connect(dsn, autocommit=True) as admin:
        guest_id = admin.execute("SELECT guest_id FROM hotel_booking.guests WHERE email = %s", (guest["email"],)).fetchone()[0]
        _, _, room, _, _ = prepare_booking(admin, "Черновики через Flask")

    guest_url = f"/catalog/guests/{guest_id}"
    guest["last_name"] = "Исправленная"
    assert "Запись сохранена" in form_post(client, f"{guest_url}/edit", guest).text
    listing = client.get("/catalog/guests", query_string={"q": "Исправленная", "sort": "desc"})
    assert "Исправленная" in listing.text

    values = {"room_id": room, "check_in": "2032-05-10", "check_out": "2032-05-12",
              "guest_id": [guest_id], "requests": "Первый текст", "action": "save"}
    draft = form_post(client, "/bookings/new", values, follow=False)
    assert draft.status_code == 302
    path = urlparse(draft.location).path
    assert client.get(f"{path}/edit").status_code == 200
    values["requests"] = "Новые пожелания"
    assert "Новые пожелания" in form_post(client, f"{path}/edit", values).text
    assert "Черновик удалён" in form_post(client, f"{path}/delete").text
    assert client.get(path).status_code == 404
    assert "Запись удалена" in form_post(client, f"{guest_url}/delete").text


def test_flask_revenue_report_and_refresh(staff_app):
    app, dsn = staff_app
    with psycopg.connect(dsn, autocommit=True) as admin:
        _, _, _, booking, guests = prepare_booking(admin, "Отель для отчёта Flask")
        admin.execute("SELECT hotel_booking.confirm_booking(%s, %s)", (booking, guests))
        admin.execute("SELECT hotel_booking.check_in_booking(%s, 10000, %s)", (booking, ARRIVAL))
    client = app.test_client()
    assert client.get("/reports/08_revenue_ranking").status_code == 200
    response = form_post(client, "/reports/refresh-revenue?month=2026-12")
    assert response.status_code == 200
    assert "Сводка выручки обновлена" in response.text
    assert "Отель для отчёта Flask" in response.text and "10 000,00" in response.text


def test_flask_room_catalog_filters_paginates_and_edits(staff_app):
    app, dsn = staff_app
    with psycopg.connect(dsn, autocommit=True) as admin:
        hotel, category, _, _, _ = prepare_booking(admin, "Номера с пагинацией")
        admin.execute("""
            INSERT INTO hotel_booking.rooms (hotel_id, room_type_id, room_number, nightly_rate)
            SELECT %s, %s, 'PAGE-' || lpad(n::text, 2, '0'), 4500 FROM generate_series(1, 16) AS numbers(n)
        """, (hotel, category))
    client = app.test_client()
    first = client.get("/catalog/rooms", query_string={"q": "PAGE-", "sort": "desc"})
    assert first.status_code == 200 and "PAGE-16" in first.text and "PAGE-01" not in first.text
    assert "Далее" in first.text
    second = client.get("/catalog/rooms", query_string={"q": "PAGE-", "sort": "desc", "page": 2})
    assert "PAGE-01" in second.text and "PAGE-16" not in second.text

    client.get("/catalog/rooms/new")
    values = {"hotel_id": hotel, "room_type_id": category, "room_number": "Новый номер", "nightly_rate": "5100"}
    assert "Запись сохранена" in form_post(client, "/catalog/rooms/new", values).text
    with psycopg.connect(dsn) as admin:
        room = admin.execute(
            "SELECT room_id FROM hotel_booking.rooms WHERE hotel_id = %s AND room_number = 'Новый номер'", (hotel,),
        ).fetchone()[0]
    edited = form_post(client, f"/catalog/rooms/{room}/edit", {"room_number": "Исправленный номер", "nightly_rate": "5200"})
    assert "Запись сохранена" in edited.text
    assert "Запись удалена" in form_post(client, f"/catalog/rooms/{room}/delete").text
