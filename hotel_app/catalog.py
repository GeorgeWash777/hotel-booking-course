# Справочники отелей, номеров и гостей.
from dataclasses import dataclass

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
import psycopg
from psycopg import sql

from .web import PAGE_SIZE, db, money, page_number, positive_int, validation_message


blueprint = Blueprint("catalog", __name__, url_prefix="/catalog")


@dataclass(frozen=True)
class Field:
    key: str
    title: str
    kind: str = "text"
    optional: bool = False
    fixed: bool = False


CATALOGS = {
    "hotels": ("Отели", "hotel_id", (
        Field("name", "Название"), Field("city", "Город"), Field("address", "Адрес"),
    )),
    "room_types": ("Категории номеров", "room_type_id", (
        Field("name", "Название"), Field("max_guests", "Вместимость", "integer", fixed=True),
    )),
    "rooms": ("Номера", "room_id", (
        Field("room_number", "Номер"), Field("hotel_id", "Отель", "hotel", fixed=True),
        Field("room_type_id", "Категория", "category", fixed=True),
        Field("nightly_rate", "Тариф за ночь, ₽", "money"),
    )),
    "guests": ("Гости", "guest_id", (
        Field("last_name", "Фамилия"), Field("first_name", "Имя"), Field("phone", "Телефон", optional=True),
        Field("email", "Электронная почта", "email", optional=True),
    )),
}


def catalog(entity):
    if entity not in CATALOGS:
        abort(404)
    title, key, fields = CATALOGS[entity]
    return title, sql.Identifier("hotel_booking", entity), sql.Identifier(key), key, fields


def reference_options(entity):
    if entity != "rooms":
        return {}
    hotels = db().execute("SELECT hotel_id, city || ' · ' || name AS label FROM hotel_booking.hotels ORDER BY city, name").fetchall()
    categories = db().execute("SELECT room_type_id, name FROM hotel_booking.room_types ORDER BY name").fetchall()
    return {
        "hotel": {row["hotel_id"]: row["label"] for row in hotels},
        "category": {row["room_type_id"]: row["name"] for row in categories},
    }


@blueprint.get("/<entity>")
def list_records(entity):
    title, table, identifier, key, fields = catalog(entity)
    term = request.args.get("q", "").strip()
    descending = request.args.get("sort") == "desc"
    page = page_number()
    source = sql.SQL("{} item").format(table)
    searchable = [sql.Identifier("item", field.key) for field in fields]
    if entity == "rooms":
        source += sql.SQL(" JOIN hotel_booking.hotels h USING (hotel_id) JOIN hotel_booking.room_types t USING (room_type_id)")
        searchable += [sql.Identifier("h", "name"), sql.Identifier("h", "city"), sql.Identifier("t", "name")]
    direction = sql.SQL("DESC" if descending else "ASC")
    query = sql.SQL("""
        SELECT item.* FROM {}
        WHERE concat_ws(' ', {}) ILIKE %s
        ORDER BY {} {}, {} LIMIT %s OFFSET %s
    """).format(source, sql.SQL(", ").join(searchable), sql.Identifier("item", fields[0].key), direction, identifier)
    rows = db().execute(query, (f"%{term}%", PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)).fetchall()
    return render_template("catalog.html", title=title, entity=entity, rows=rows[:PAGE_SIZE],
                           fields=fields, key=key, term=term, descending=descending,
                           page=page, has_next=len(rows) > PAGE_SIZE, options=reference_options(entity))


def read_field(field, values):
    value = values.get(field.key, "").strip()
    if field.optional and not value:
        return None
    if field.kind in {"hotel", "category", "integer"}:
        return positive_int(value, field.title, 32767 if field.kind == "integer" else 2_147_483_647)
    if field.kind == "money":
        return money(value, field.title)
    if not value:
        raise ValueError(f"Заполните поле «{field.title}».")
    if field.kind == "email" and ("@" not in value or any(char.isspace() for char in value)):
        raise ValueError("Проверьте адрес электронной почты.")
    return value


@blueprint.route("/<entity>/new", methods=["GET", "POST"])
@blueprint.route("/<entity>/<int:record_id>/edit", methods=["GET", "POST"])
def edit_record(entity, record_id=None):
    title, table, identifier, _, fields = catalog(entity)
    values = {}
    if record_id is not None:
        values = db().execute(sql.SQL("SELECT * FROM {} WHERE {} = %s").format(table, identifier), (record_id,)).fetchone()
        if values is None:
            abort(404)

    problem = False
    if request.method == "POST":
        editable = [field for field in fields if record_id is None or not field.fixed]
        values.update(request.form)
        try:
            values_to_write = [read_field(field, values) for field in editable]
            names = [sql.Identifier(field.key) for field in editable]
            placeholders = [sql.Placeholder()] * len(names)
            if record_id is None:
                query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    table, sql.SQL(", ").join(names), sql.SQL(", ").join(placeholders),
                )
            else:
                assignments = [sql.SQL("{} = {}").format(name, placeholder) for name, placeholder in zip(names, placeholders, strict=True)]
                query = sql.SQL("UPDATE {} SET {} WHERE {} = %s").format(
                    table, sql.SQL(", ").join(assignments), identifier,
                )
                values_to_write.append(record_id)
            if db().execute(query, values_to_write).rowcount == 0:
                abort(404)
            flash("Запись сохранена.", "success")
            return redirect(url_for("catalog.list_records", entity=entity))
        except (ValueError, psycopg.Error) as error:
            flash(validation_message(error), "error")
            problem = True

    return render_template("catalog_form.html", title=title, entity=entity, fields=fields,
                           values=values, record_id=record_id, options=reference_options(entity)), 422 if problem else 200


@blueprint.post("/<entity>/<int:record_id>/delete")
def delete_record(entity, record_id):
    _, table, identifier, _, _ = catalog(entity)
    try:
        result = db().execute(sql.SQL("DELETE FROM {} WHERE {} = %s").format(table, identifier), (record_id,))
        if result.rowcount == 0:
            abort(404)
        flash("Запись удалена.", "success")
    except psycopg.Error as error:
        flash(validation_message(error), "error")
    return redirect(url_for("catalog.list_records", entity=entity))
