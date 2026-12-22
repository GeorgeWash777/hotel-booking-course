# Формы отчётов и вывод результатов.
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
import psycopg

from scripts.run_report import load_report

from .web import calendar_date, db, positive_int, validation_message


blueprint = Blueprint("reports", __name__, url_prefix="/reports")
REPORTS = {
    "01_available_rooms": ("Свободные номера", ("city", "guests", "check_in", "check_out")),
    "02_arrivals": ("Заезды на дату", ("hotel_id", "arrival_date")),
    "03_guest_history": ("История гостя", ("guest_id", "from_date", "to_date")),
    "04_overdue_departures": ("Просроченные выезды", ("as_of",)),
    "05_returning_guests": ("Постоянные гости", ("from_date", "to_date", "min_stays")),
    "06_cancellation_rate": ("Доля отмен", ("city", "from_date", "to_date")),
    "07_monthly_occupancy": ("Загрузка по месяцам", ("city", "from_month", "to_month")),
    "08_revenue_ranking": ("Рейтинг по выручке", ("month",)),
}
LABELS = {
    "city": "Город", "guests": "Гостей", "check_in": "Заезд", "check_out": "Выезд",
    "hotel_id": "Отель", "arrival_date": "Дата заезда", "guest_id": "ID гостя",
    "from_date": "Начало периода", "to_date": "Конец периода (исключая дату)",
    "as_of": "На дату", "min_stays": "От скольких проживаний",
    "from_month": "С месяца", "to_month": "До месяца (не включая)", "month": "Месяц оплаты",
    "room_id": "ID номера", "hotel": "Отель", "room_number": "Номер", "room_type": "Категория",
    "max_guests": "Вместимость", "nightly_rate": "За ночь, ₽", "booking_id": "Бронь",
    "active_stay_checkout_date": "Плановый выезд текущих гостей",
    "check_in_date": "Заезд по брони", "check_out_date": "Выезд по брони", "status": "Статус",
    "guest_count": "Гостей", "hotel_name": "Отель", "booking_total": "Стоимость, ₽",
    "amount_paid": "Оплачено, ₽", "checked_in_at": "Заезд", "checked_out_at": "Выезд",
    "days_overdue": "Дней просрочки", "last_name": "Фамилия", "first_name": "Имя",
    "completed_stays": "Проживаний", "total_bookings": "Броней", "cancelled_bookings": "Отменено",
    "cancellation_pct": "Доля отмен, %", "month_start": "Месяц", "booked_nights": "Забронировано ночей",
    "possible_nights": "Доступно ночей", "occupancy_pct": "Загрузка, %", "change_pp": "Изменение, п. п.",
    "payment_month": "Месяц оплаты", "payment_count": "Оплат", "revenue": "Выручка, ₽", "position": "Место",
}
NUMBERS = {"guests", "hotel_id", "guest_id", "min_stays"}
MONTHS = {"from_month", "to_month", "month"}


def parse_parameters(keys):
    parameters = {}
    for key in keys:
        value = request.args.get(key, "").strip()
        if key == "city":
            if not value:
                raise ValueError("Укажите город.")
            parameters[key] = value
        elif key in NUMBERS:
            parameters[key] = positive_int(value, LABELS[key])
        elif key in MONTHS:
            parameters[key] = calendar_date(value + "-01" if len(value) == 7 else value, LABELS[key])
            if parameters[key].day != 1:
                raise ValueError("Выберите первое число месяца.")
        else:
            parameters[key] = calendar_date(value, LABELS[key])
    for first, last in (("from_date", "to_date"), ("from_month", "to_month"), ("check_in", "check_out")):
        if first in parameters and parameters[first] >= parameters[last]:
            raise ValueError("Начало периода должно быть раньше конца.")
    return parameters


@blueprint.get("/")
def index():
    return redirect(url_for("reports.show", name="01_available_rooms"))


@blueprint.get("/<name>")
def show(name):
    if name not in REPORTS:
        abort(404)
    title, keys = REPORTS[name]
    rows = None
    columns = []
    truncated = False
    if request.args:
        try:
            with db().execute(load_report(name), parse_parameters(keys)) as result:
                columns = [column.name for column in result.description]
                rows = result.fetchmany(201)
                truncated = len(rows) > 200
        except (ValueError, psycopg.Error) as error:
            flash(validation_message(error), "error")
    return render_template("reports.html", name=name, title=title, reports=REPORTS, keys=keys, labels=LABELS,
                           numbers=NUMBERS, months=MONTHS, rows=rows, columns=columns, truncated=truncated)


@blueprint.post("/refresh-revenue")
def refresh_revenue():
    try:
        db().execute("SELECT hotel_booking.refresh_revenue()")
        flash("Сводка выручки обновлена.", "success")
    except psycopg.Error as error:
        flash(validation_message(error), "error")
    return redirect(url_for("reports.show", name="08_revenue_ranking", month=request.args.get("month") or None))
