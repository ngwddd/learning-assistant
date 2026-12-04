"""Open a short-lived SQLite facade under the process and workspace locks."""
from contextlib import closing, contextmanager
from threading import Lock

from store import Store


class WorkspaceRepository:
    def __init__(self, workspace, *, create=True, prepared_only=False):
        self.workspace = workspace
        self.lock = Lock()
        self._schemas = {}
        self.create = create
        self.prepared_only = prepared_only

    @contextmanager
    def open(self):
        with self.lock, closing(Store(self.workspace, schema_cache=self._schemas, runtime=True,
                                      create=self.create, prepared_only=self.prepared_only)) as store, store.operation():
            yield store
