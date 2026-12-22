# Подключение к базе и проверка полей форм.
# Подключение к базе и проверка полей форм.
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from flask import current_app, g, request, url_for
import psycopg
from psycopg.rows import dict_row


PAGE_SIZE = 15
MOSCOW = ZoneInfo("Europe/Moscow")


def db():
    if "db" not in g:
        g.db = psycopg.connect(current_app.config["DATABASE_DSN"], autocommit=True, row_factory=dict_row)
    return g.db


def close_db(error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def page_number():
    return max(1, min(request.args.get("page", 1, type=int), 10_000))


def page_link(page):
    parameters = request.args.to_dict()
    parameters.update(request.view_args or {})
    parameters["page"] = page
    return url_for(request.endpoint, **parameters)


def positive_int(value, label, maximum=2_147_483_647):
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}. Введите целое число.") from None
    if not 1 <= number <= maximum:
        raise ValueError(f"{label}. Введите число от 1 до {maximum}.")
    return number


def money(value, label, maximum=Decimal("99999999.99")):
    try:
        amount = Decimal(value)
        if amount.is_finite() and 0 < amount <= maximum and amount == amount.quantize(Decimal("0.01")):
            return amount
    except (InvalidOperation, TypeError):
        pass
    raise ValueError(f"{label}. Введите сумму больше нуля с точностью до копеек.")


def calendar_date(value, label):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}. Введите дату в формате ГГГГ-ММ-ДД.") from None


def local_datetime(value):
    try:
        moment = datetime.fromisoformat(value)
        if "T" in value and moment.tzinfo is None:
            return moment.replace(tzinfo=MOSCOW)
    except (ValueError, TypeError):
        pass
    raise ValueError("Укажите дату и время по Москве.")


def validation_message(error):
    if isinstance(error, ValueError):
        return str(error)
    if isinstance(error, psycopg.OperationalError):
        raise error
    if error.diag.constraint_name == "stays_no_room_overlap":
        return "В это время номер занят другими гостями. Проверьте время заезда и выезда."
    if error.sqlstate == "23P01":
        return "На эти даты номер уже занят. Выберите другой номер или измените даты."
    if error.diag.constraint_name == "booking_guest_capacity":
        return "Количество гостей превышает вместимость номера."
    if error.diag.constraint_name == "booking_payment_amount":
        return "Оплата должна совпасть с итоговой стоимостью брони."
    if error.diag.constraint_name == "bookings_one_checked_in_per_room_idx":
        return "Номер ещё занят. Сначала оформите выезд предыдущих гостей."
    if error.sqlstate == "22023":
        return error.diag.message_primary
    return {
        "P0002": "Запись не найдена. Обновите страницу.",
        "23503": "Связанная запись отсутствует или ещё используется.",
        "23505": "Такая запись уже есть.",
        "23514": "Проверьте данные в форме.",
    }.get(error.sqlstate, "Ошибка базы данных.")
