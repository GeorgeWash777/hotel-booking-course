# Запуск SQL-отчёта из терминала.
import argparse
import csv
from pathlib import Path
import re
import sys

import psycopg


REPORTS = Path(__file__).resolve().parents[1] / "db" / "reports"


def load_report(name):
    if not re.fullmatch(r"[0-9]{2}_[a-z_]+", name):
        raise ValueError(f"Недопустимое имя отчёта: {name}")
    return (REPORTS / f"{name}.sql").read_text(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Вывести отчёт в формате TSV")
    parser.add_argument("report", choices=sorted(path.stem for path in REPORTS.glob("*.sql")))
    parser.add_argument("parameters", nargs="*", metavar="имя=значение")
    args = parser.parse_args()

    query = load_report(args.report)
    expected = set(re.findall(r"%\((\w+)\)s", query))
    supplied = {}
    for argument in args.parameters:
        key, separator, value = argument.partition("=")
        if not separator or key not in expected or key in supplied or not value:
            parser.error(f"Некорректный параметр: {argument}")
        supplied[key] = value
    missing = expected - supplied.keys()
    if missing:
        parser.error(f"Укажите параметры: {', '.join(sorted(missing))}")

    try:
        with psycopg.connect() as connection, connection.execute(query, supplied) as result:
            writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
            writer.writerow(column.name for column in result.description)
            writer.writerows(result)
    except psycopg.Error as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
