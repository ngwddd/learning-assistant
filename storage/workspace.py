"""Open a short-lived SQLite facade under the process and workspace locks."""
from contextlib import closing, contextmanager
from threading import Lock

from store import Store


class WorkspaceRepository:
    def __init__(self, workspace):
        self.workspace = workspace
        self.lock = Lock()
        self._schemas = {}

    @contextmanager
    def open(self):
        with self.lock, closing(Store(self.workspace, schema_cache=self._schemas)) as store, store.operation():
            yield store
