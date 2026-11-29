"""Measure local agenda and memory queries for 5,000 independently persisted cards."""

from contextlib import closing
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_core import agenda, retention
from store import Store


def benchmark(label, query, expected):
    samples = []
    for _ in range(8):
        start = perf_counter()
        assert expected(query())
        samples.append((perf_counter() - start) * 1000)
    print(f"{label}: median {median(samples):.1f} ms; max {max(samples):.1f} ms")


def main():
    size = 5000
    with TemporaryDirectory(prefix="study-memory-scale-") as root, closing(Store(root)) as store, store.operation():
        db = store.main
        with db:
            batch = retention.import_cards(db, [
                {"front": f"Question {i}", "back": f"Answer {i}", "hint": "Check the clue"}
                for i in range(size)], "Benchmark", {"origin": "synthetic"})
            db.execute("UPDATE memory_item SET state='active'")
        benchmark("due queue", lambda: retention.due(db, retention.now()), lambda rows: len(rows) == size)
        benchmark("daily agenda", lambda: agenda.today(store, 480),
                  lambda data: len(data["scheduled"]) + len(data["remaining"]) == size)
        benchmark("recall statistics", lambda: retention.statistics(db, batch), lambda data: data["total"] == size)


if __name__ == "__main__":
    main()
