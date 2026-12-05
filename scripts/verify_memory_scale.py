"""Measure local agenda and memory queries for 5,000 independently persisted cards."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import timedelta
from math import ceil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Lock
from unittest.mock import patch
from collections import Counter
import secrets
import shutil
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_core import agenda, retention
from learning_web.application import Application
from store import Store
from scripts.verify_phase7_local import reboot, request


def benchmark(label, query, expected, repetitions):
    samples = []
    for _ in range(repetitions):
        start = perf_counter()
        assert expected(query())
        samples.append((perf_counter() - start) * 1000)
    report(label, samples)


def report(label, samples):
    samples.sort()
    repetitions = len(samples)
    p95 = samples[ceil(0.95 * repetitions) - 1]
    p99 = samples[ceil(0.99 * repetitions) - 1]
    print(f"{label}: n={repetitions}, P50 {median(samples):.1f} ms, P95 {p95:.1f} ms, P99 {p99:.1f} ms")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=50000)
    parser.add_argument("--repetitions", type=int, default=100)
    parser.add_argument("--mixed", action="store_true", help="Include long, failed, assisted and pending recall, practice cycles and concurrent local API calls")
    parser.add_argument("--workers", type=int, nargs="+", default=[2], choices=range(1, 65))
    parser.add_argument("--allocations", action="store_true", help="Measure a separate Python allocation peak for statistics")
    parser.add_argument("--workspaces", type=int, default=1, help="Independent synthetic workspaces sharing one HTTP listener")
    arguments = parser.parse_args()
    if not 1 <= arguments.workspaces <= 64:
        parser.error("--workspaces must be between 1 and 64")
    if arguments.repetitions < 1:
        parser.error("--repetitions must be positive")
    if arguments.events < 0:
        parser.error("--events must be non-negative")
    size = 5000
    with TemporaryDirectory(prefix="study-memory-scale-") as root:
        workspace = Path(root) / "bench"
        measure_workspace(workspace, arguments, size)
        if arguments.mixed:
            exercise_concurrent_api(workspace, arguments.repetitions, size, arguments.workers, arguments.workspaces)


def measure_workspace(root, arguments, size):
    with closing(Store(root)) as store, store.operation():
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
            if arguments.mixed:
                make_mixed(db, ids, timestamp, arguments.events)
        print(f"{size} cards; {arguments.events} historical synthetic recall events")
        benchmark("due queue", lambda: retention.due(db, retention.now()), lambda rows: len(rows) == size - (8 if arguments.mixed else 0), arguments.repetitions)
        benchmark("daily agenda", lambda: agenda.today(store, 480),
                  lambda data: len(data["scheduled"]) + len(data["remaining"]) == size - (8 if arguments.mixed else 0), arguments.repetitions)
        benchmark("recall statistics", lambda: retention.statistics(db, batch), lambda data: data["total"] == size, arguments.repetitions)
        def sqlite_write():
            with db:
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('bench_write',?)", (str(perf_counter()),))
            return True

        benchmark("SQLite single-row commit", sqlite_write, bool, arguments.repetitions)
        if arguments.allocations:
            tracemalloc.start()
            retention.statistics(db, batch)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            print(f"statistics Python allocations peak: {peak / (1024 * 1024):.2f} MiB")


def make_mixed(db, ids, timestamp, events):
    segments = (
        ("long", "correct", "exact", "none", 604800),
        ("long", "miss", "exact", "none", 2592000),
        ("quick", "assisted", "recorded", "hint", None),
        ("test", "correct", "model_review", "none", None),
    )
    for index, (mode, verdict, assurance, assistance, interval) in enumerate(segments):
        db.execute("UPDATE recall_event SET mode=?,verdict=?,assurance=?,assistance=?,retention_s=?,scheduled_at=? "
                   "WHERE (rowid-1)%?=?", (mode, verdict, assurance, assistance, interval,
                                           timestamp if interval else None, len(segments), index))
    for index, ident in enumerate(ids[:8]):
        db.execute("UPDATE memory_content SET kind='open' WHERE item_id=?", (ident,))
        db.execute("INSERT INTO recall_event (id,item_id,revision,direction,mode,started_at,submitted_at,timezone_offset,status,"
                   "verdict,answer) VALUES (?,?,1,'forward','long',?,?,0,'finished','pending','synthetic')",
                   (f"pending-{index}", ident, timestamp, timestamp))
    assert db.execute("SELECT COUNT(*) FROM recall_event").fetchone()[0] == events + 8


def exercise_concurrent_api(root, repetitions, size, worker_counts, workspace_count=1):
    app = Application(root)

    def call(route, args, key=None):
        return app.execute(route, args, key)[1]

    for index in range(3):
        call("goals/open", {"raw_goal": f"Local synthetic course {index}"}, f"setup-{index}")
    upcoming = retention.stamp(retention.now() + timedelta(hours=1))
    for index in range(3):
        plan = call("practice/create", {"title": "Synthetic practice", "domain": "study",
                    "goal": "Review a fictional written exercise",
                    "tasks": [{"title": "Read the sample", "due_at": upcoming, "minutes": 5, "recovery": "Pause"}]},
                    f"practice-{index}")
        call("practice/confirm", {"cycle_id": plan["cycle_id"]}, f"confirm-{index}")

    roots = [root]
    for index in range(1, workspace_count):
        copy = root.with_name(f"bench-{index}")
        shutil.copytree(root, copy)
        roots.append(copy)
    apps = [app] + [Application(directory) for directory in roots[1:]]
    print(f"{workspace_count} independent workspace(s); each has the full fixture")
    def exercise(index, invoke, prefix):
        start = perf_counter()
        if index % 2:
            result = invoke((index // 2) % workspace_count, "goals/open", {"raw_goal": f"Write {index}"}, f"{prefix}-{index}")
            assert result["session_id"]
        else:
            agenda_result = invoke((index // 2) % workspace_count, "agenda/today", {}, None)
            assert agenda_result["pending_memory_reviews"] == 8
            assert len(agenda_result["scheduled"]) + len(agenda_result["remaining"]) >= size - 8
        return index % 2, (perf_counter() - start) * 1000

    waits = []

    class TimedLock:
        def __init__(self):
            self.lock = Lock()

        def __enter__(self):
            start = perf_counter()
            self.lock.acquire()
            waits.append((perf_counter() - start) * 1000)

        def __exit__(self, *_):
            self.lock.release()

    def measure(label, invoke, workers):
        run = secrets.token_hex(8)
        waits.clear()

        def sample(index):
            try:
                kind, elapsed = exercise(index, invoke, f"{label}-{workers}-{run}")
                return kind, elapsed, None
            except AssertionError:
                raise
            except Exception as error:
                return index % 2, None, getattr(error, "code", None) or str(error)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            samples = list(pool.map(sample, range(repetitions * 2)))
        failures = Counter(error for _, _, error in samples if error is not None)
        print(f"{label} workers={workers}: failures={sum(failures.values())}/{len(samples)} {dict(failures)}")
        if waits:
            report(f"{label} workers={workers} workspace lock wait", waits)
        for operation, name in ((0, "agenda read"), (1, "goal write")):
            times = [elapsed for kind, elapsed, error in samples if kind == operation and error is None]
            if times:
                report(f"{label} workers={workers} {name}", times)
        return sum(failures.values())

    failures = 0
    for application in apps:
        application.repository.lock = TimedLock()
    tokens = [secrets.token_urlsafe(32) for directory in roots]
    credentials = {directory.name: token for directory, token in zip(roots, tokens)}
    for workers in worker_counts:
        failures += measure("application", lambda i, route, args, key: apps[i].execute(route, args, key)[1], workers)
        with patch("storage.workspace.Lock", TimedLock):
            failures += reboot(root.parent, credentials, lambda server: measure(
                "HTTP", lambda i, route, args, key: request(server, tokens[i], route, args, key=key), workers))
    if failures:
        raise SystemExit(f"{failures} benchmark requests failed")


if __name__ == "__main__":
    main()
