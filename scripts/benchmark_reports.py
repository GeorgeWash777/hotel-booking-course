# Сравнение планов запросов до и после добавления индексов.
import argparse
from pathlib import Path
from statistics import median

import psycopg

from scripts.run_report import load_report


INDEX_FILE = Path(__file__).resolve().parents[1] / "db" / "005_report_indexes.sql"
INDEX_NAMES = (
    "bookings_arrivals_date_room_idx",
    "booking_guests_guest_booking_idx",
    "bookings_open_checkout_date_idx",
)
CASES = {
    "01_available_rooms": {"city": "Москва", "guests": 2, "check_in": "2026-12-06", "check_out": "2026-12-08"},
    "02_arrivals": {"hotel_id": 1, "arrival_date": "2026-12-06"},
    "03_guest_history": {"guest_id": 300, "from_date": "2023-01-01", "to_date": "2030-01-01"},
    "04_overdue_departures": {"as_of": "2026-12-01"},
}


def plan_nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from plan_nodes(child)


def measure_reports(connection, repetitions):
    for name, parameters in CASES.items():
        # Fetch results as well as plans to check that indexing preserves values.
        query = load_report(name)
        results = connection.execute(query, parameters).fetchall()
        explain = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query
        samples = [connection.execute(explain, parameters).fetchone()[0][0] for _ in range(repetitions)]
        plan = samples[-1]["Plan"]
        nodes = list(plan_nodes(plan))
        indexes = sorted({node["Index Name"] for node in nodes if "Index Name" in node})
        booking_scans = sorted({
            node["Node Type"] for node in nodes if node.get("Relation Name") in {"bookings", "booking_guests"}
        })
        milliseconds = median(sample["Execution Time"] for sample in samples)
        buffers = int(median(
            sample["Plan"].get("Shared Hit Blocks", 0) + sample["Plan"].get("Shared Read Blocks", 0)
            for sample in samples
        ))
        yield name, results, milliseconds, buffers, booking_scans, indexes


def print_results(stage, measurements):
    for name, rows, milliseconds, buffers, scans, indexes in measurements:
        print(f"{stage} | {name} | {len(rows)} | {milliseconds:.3f} | {buffers} | "
              f"{', '.join(scans) or '—'} | {', '.join(indexes) or '—'}")


def main():
    parser = argparse.ArgumentParser(description="Сравнить отчёты до и после добавления индексов")
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("Нужен хотя бы один повтор")

    with psycopg.connect(autocommit=True) as connection:
        count = connection.execute("SELECT count(*) FROM hotel_booking.bookings").fetchone()[0]
        if count < 100_000:
            parser.error("Для замера нужна отдельная база со 100 000 броней")
        for index in INDEX_NAMES:
            if connection.execute("SELECT to_regclass(%s)", (f"hotel_booking.{index}",)).fetchone()[0]:
                parser.error(f"Индекс {index} уже есть. Используйте базу без миграции 005.")

        print(f"PostgreSQL {connection.info.server_version}; bookings: {count}; repeats: {args.repetitions}", flush=True)
        connection.execute("ANALYZE")
        before = list(measure_reports(connection, args.repetitions))
        print_results("before", before)

        with connection.transaction(force_rollback=True):
            connection.execute(INDEX_FILE.read_text(encoding="utf-8"))
            after = list(measure_reports(connection, args.repetitions))
            for previous, current in zip(before, after, strict=True):
                if previous[:2] != current[:2]:
                    raise RuntimeError(f"Изменились результаты отчёта {previous[0]}")

            print_results("after", after)
            for index in INDEX_NAMES:
                bytes_used = connection.execute(
                    "SELECT pg_relation_size(%s::regclass)", (f"hotel_booking.{index}",),
                ).fetchone()[0]
                print(f"size | {index} | {bytes_used}")


if __name__ == "__main__":
    main()
