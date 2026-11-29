"""Measure local agenda and memory queries for 5,000 independently persisted cards."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import timedelta
from math import ceil
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_core import agenda, retention
from store import Store


def benchmark(label, query, expected, repetitions):
    samples = []
    for _ in range(repetitions):
        start = perf_counter()
        assert expected(query())
        samples.append((perf_counter() - start) * 1000)
    samples.sort()
    p95 = samples[ceil(0.95 * repetitions) - 1]
    p99 = samples[ceil(0.99 * repetitions) - 1]
    print(f"{label}: n={repetitions}, P50 {median(samples):.1f} ms, P95 {p95:.1f} ms, P99 {p99:.1f} ms")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=50000)
    parser.add_argument("--repetitions", type=int, default=20)
    arguments = parser.parse_args()
    if arguments.repetitions < 1:
        parser.error("--repetitions must be positive")
    if arguments.events < 0:
        parser.error("--events must be non-negative")
    size = 5000
    with TemporaryDirectory(prefix="study-memory-scale-") as root, closing(Store(root)) as store, store.operation():
        db = store.main
        with db:
            batch = retention.import_cards(db, [
                {"front": f"Question {i}", "back": f"Answer {i}", "hint": "Check the clue"}
                for i in range(size)], "Benchmark", {"origin": "synthetic"})
            db.execute("UPDATE memory_item SET state='active'")
            ids = [row[0] for row in db.execute("SELECT id FROM memory_item ORDER BY rowid")]
            timestamp = retention.stamp(retention.now() - timedelta(days=10))
            events = ((f"synthetic-{index}", ids[index % size], timestamp, timestamp, timestamp, timestamp)
                      for index in range(arguments.events))
            db.executemany("INSERT INTO recall_event (id,item_id,started_at,submitted_at,evaluated_at,exposed_at,revision,"
                           "direction,mode,timezone_offset,status,verdict,assurance) "
                           "VALUES (?,?,?,?,?,?,1,'forward','quick',0,'finished','correct','exact')", events)
        print(f"{size} cards; {arguments.events} historical synthetic recall events")
        benchmark("due queue", lambda: retention.due(db, retention.now()), lambda rows: len(rows) == size, arguments.repetitions)
        benchmark("daily agenda", lambda: agenda.today(store, 480),
                  lambda data: len(data["scheduled"]) + len(data["remaining"]) == size, arguments.repetitions)
        benchmark("recall statistics", lambda: retention.statistics(db, batch), lambda data: data["total"] == size, arguments.repetitions)


if __name__ == "__main__":
    main()
