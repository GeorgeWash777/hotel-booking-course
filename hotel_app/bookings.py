# Поиск номеров и работа с бронями.
from datetime import datetime, timedelta
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
import psycopg
from psycopg import sql

from scripts.run_report import load_report

from .web import MOSCOW, PAGE_SIZE, calendar_date, db, local_datetime, money, page_number, positive_int, validation_message


blueprint = Blueprint("bookings", __name__)
STATUSES = {
    "draft": "Черновик",
    "confirmed": "Подтверждена",
    "checked_in": "Заселение",
    "completed": "Завершена",
    "cancelled": "Отменена",
}
SORTS = {
    "recent": ("Сначала новые", "d.booking_id DESC"),
    "arrival": ("По дате заезда", "d.check_in_date, d.booking_id"),
    "price": ("По стоимости", "d.booking_total, d.booking_id"),
}


def hotel_options():
    return db().execute("SELECT hotel_id, name, city FROM hotel_booking.hotels ORDER BY city, name").fetchall()


@blueprint.get("/bookings")
def list_bookings():
    status = request.args.get("status", "")
    status = status if status in STATUSES else ""
    hotel = request.args.get("hotel_id", 0, type=int)
    if not 0 <= hotel <= 2_147_483_647:
        hotel = 0
    sort = request.args.get("sort", "recent")
    sort = sort if sort in SORTS else "recent"
    page = page_number()
    query = sql.SQL("""
        SELECT d.*, (SELECT count(*) FROM hotel_booking.booking_guests g WHERE g.booking_id = d.booking_id) AS guest_count
        FROM hotel_booking.v_booking_details d
        WHERE (%(status)s = '' OR d.status = %(status)s)
          AND (%(hotel)s = 0 OR d.hotel_id = %(hotel)s)
        ORDER BY {} LIMIT %(limit)s OFFSET %(offset)s
    """).format(sql.SQL(SORTS[sort][1]))
    rows = db().execute(query, {
        "status": status, "hotel": hotel, "limit": PAGE_SIZE + 1, "offset": (page - 1) * PAGE_SIZE,
    }).fetchall()
    return render_template("bookings.html", bookings=rows[:PAGE_SIZE], has_next=len(rows) > PAGE_SIZE,
                           page=page, statuses=STATUSES, status=status, hotels=hotel_options(),
                           hotel=hotel, sorts=SORTS, sort=sort)


@blueprint.get("/availability")
def availability():
    today = datetime.now(MOSCOW).date()
    filters = {name: request.args.get(name, default) for name, default in {
        "city": "", "guests": "1", "check_in": today.isoformat(), "check_out": (today + timedelta(days=1)).isoformat(),
    }.items()}
    rooms = None
    if request.args:
        try:
            dates = validate_dates(filters)
            guests = positive_int(filters["guests"], "Количество гостей", 32767)
            city = filters["city"].strip()
            if not city:
                raise ValueError("Выберите город.")
            rooms = db().execute(load_report("01_available_rooms"), {
                "city": city, "guests": guests, "check_in": dates[0], "check_out": dates[1],
            }).fetchall()
        except ValueError as error:
            flash(str(error), "error")
    cities = db().execute("SELECT DISTINCT city FROM hotel_booking.hotels ORDER BY city").fetchall()
    return render_template("availability.html", filters=filters, cities=cities, rooms=rooms)


def validate_dates(values):
    start = calendar_date(values.get("check_in"), "Дата заезда")
    end = calendar_date(values.get("check_out"), "Дата выезда")
    if start >= end:
        raise ValueError("Дата выезда должна быть позже даты заезда.")
    return start, end


def get_booking(booking_id):
    booking = db().execute("""
        SELECT d.*, b.special_requests, p.amount, s.checked_in_at, s.checked_out_at
        FROM hotel_booking.v_booking_details d
        JOIN hotel_booking.bookings b USING (booking_id)
        LEFT JOIN hotel_booking.payments p USING (booking_id)
        LEFT JOIN hotel_booking.stays s USING (booking_id)
        WHERE d.booking_id = %s
    """, (booking_id,)).fetchone()
    if booking is None:
        abort(404)
    guests = db().execute("""
        SELECT g.guest_id, g.first_name, g.last_name
        FROM hotel_booking.booking_guests bg
        JOIN hotel_booking.guests g USING (guest_id)
        WHERE bg.booking_id = %s ORDER BY g.last_name, g.first_name, g.guest_id
    """, (booking_id,)).fetchall()
    return booking, guests


@blueprint.get("/bookings/<int:booking_id>")
def show_booking(booking_id):
    booking, guests = get_booking(booking_id)
    return render_template("booking.html", booking=booking, guests=guests, statuses=STATUSES,
                           now=datetime.now(MOSCOW).strftime("%Y-%m-%dT%H:%M"))


@blueprint.route("/bookings/new", methods=["GET", "POST"])
@blueprint.route("/bookings/<int:booking_id>/edit", methods=["GET", "POST"])
def edit_booking(booking_id=None):
    if booking_id is None:
        values = {key: request.args.get(key, "") for key in ("room_id", "check_in", "check_out")}
        chosen = []
    else:
        booking, guests = get_booking(booking_id)
        if booking["status"] != "draft":
            abort(409, description="Редактировать можно только черновик брони.")
        values = {
            "room_id": str(booking["room_id"]), "check_in": booking["check_in_date"],
            "check_out": booking["check_out_date"], "requests": booking["special_requests"] or "",
        }
        chosen = [str(guest["guest_id"]) for guest in guests]

    problem = False
    if request.method == "POST":
        values = request.form
        chosen = request.form.getlist("guest_id")
        try:
            room_id = positive_int(values.get("room_id"), "Номер")
            start, end = validate_dates(values)
            guests = [positive_int(value, "Гость") for value in chosen]
            action = values.get("action")
            if action not in {"save", "confirm"}:
                abort(400)
            if action == "confirm" and not guests:
                raise ValueError("Выберите хотя бы одного гостя, чтобы подтвердить бронь.")
            with db().transaction():
                saved = db().execute(
                    "SELECT hotel_booking.save_draft(%s, %s, %s, %s, %s, %s) AS booking_id",
                    (booking_id, room_id, start, end, guests if action == "save" else [], values.get("requests", "")),
                ).fetchone()["booking_id"]
                if action == "confirm":
                    db().execute("SELECT hotel_booking.confirm_booking(%s, %s)", (saved, guests))
            flash("Бронь подтверждена." if action == "confirm" else "Черновик сохранён.", "success")
            return redirect(url_for("bookings.show_booking", booking_id=saved))
        except (ValueError, psycopg.Error) as error:
            flash(validation_message(error), "error")
            problem = True

    rooms = db().execute("""
        SELECT r.room_id, r.room_number, h.name AS hotel, h.city, t.max_guests, r.nightly_rate
        FROM hotel_booking.rooms r JOIN hotel_booking.hotels h USING (hotel_id)
        JOIN hotel_booking.room_types t USING (room_type_id)
        ORDER BY h.city, h.name, r.room_number
    """).fetchall()
    guests = db().execute("""
        SELECT guest_id, first_name, last_name FROM hotel_booking.guests
        ORDER BY last_name, first_name, guest_id
    """).fetchall()
    return render_template("booking_form.html", booking_id=booking_id, values=values,
                           rooms=rooms, guests=guests, chosen=chosen), 422 if problem else 200


@blueprint.post("/bookings/<int:booking_id>/<any('check-in','check-out','cancel','delete'):action>")
def booking_action(booking_id, action):
    get_booking(booking_id)
    try:
        if action == "check-in":
            amount = money(request.form.get("amount"), "Оплата", Decimal("999999999999999999.99"))
            moment = local_datetime(request.form.get("moment"))
            db().execute("SELECT hotel_booking.check_in_booking(%s, %s, %s)", (booking_id, amount, moment))
            message = "Гости заселены, оплата записана."
        elif action == "check-out":
            moment = local_datetime(request.form.get("moment"))
            db().execute("SELECT hotel_booking.check_out_booking(%s, %s)", (booking_id, moment))
            message = "Выезд оформлен."
        elif action == "cancel":
            db().execute("SELECT hotel_booking.cancel_booking(%s)", (booking_id,))
            message = "Бронь отменена."
        else:
            db().execute("SELECT hotel_booking.delete_draft(%s)", (booking_id,))
            flash("Черновик удалён.", "success")
            return redirect(url_for("bookings.list_bookings"))
        flash(message, "success")
    except (ValueError, psycopg.Error) as error:
        flash(validation_message(error), "error")
    return redirect(url_for("bookings.show_booking", booking_id=booking_id))
