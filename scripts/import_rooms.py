# Импорт номеров из CSV.
import argparse
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg


FIELDS = ("hotel_id", "room_type_id", "room_number", "nightly_rate")
INSERT_ROOM = """
    INSERT INTO hotel_booking.rooms (hotel_id, room_type_id, room_number, nightly_rate)
    VALUES (%s, %s, %s, %s)
"""


def import_rooms(connection, csv_path):
    with csv_path.open(encoding="utf-8-sig", newline="") as source, connection.transaction():
        rows = csv.DictReader(source, strict=True)
        if tuple(rows.fieldnames or ()) != FIELDS:
            raise ValueError(f"Ожидались столбцы: {', '.join(FIELDS)}")

        imported = 0
        for row in rows:
            line = rows.line_num
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Строка {line}: неверное количество полей")

            try:
                hotel = int(row["hotel_id"])
                category = int(row["room_type_id"])
                rate = Decimal(row["nightly_rate"])
            except (ValueError, InvalidOperation) as error:
                raise ValueError(f"Строка {line}: неверный идентификатор или тариф") from error

            room = row["room_number"].strip()
            if (
                hotel <= 0 or category <= 0 or not room
                or not rate.is_finite() or not 0 < rate <= Decimal("99999999.99")
                or rate != rate.quantize(Decimal("0.01"))
            ):
                raise ValueError(f"Строка {line}: проверьте номер комнаты, идентификаторы и тариф")

            try:
                connection.execute(INSERT_ROOM, (hotel, category, room, rate))
            except psycopg.Error as error:
                detail = error.diag.message_primary
                raise ValueError(f"Строка {line}: {detail}") from error
            imported += 1

        return imported


def main():
    parser = argparse.ArgumentParser(description="Загрузить список номеров из CSV")
    parser.add_argument("csv_path", type=Path)
    args = parser.parse_args()

    try:
        with psycopg.connect() as connection:
            imported = import_rooms(connection, args.csv_path)
    except psycopg.OperationalError as error:
        parser.exit(1, f"Не удалось подключиться к PostgreSQL: {error}\n")
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"Импорт отменён: {error}\n")

    print(f"Загружено номеров: {imported}")


if __name__ == "__main__":
    main()
