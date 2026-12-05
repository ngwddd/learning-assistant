"""Map authenticated accounts to the existing, isolated learning workspaces."""

from collections import OrderedDict
from pathlib import Path
import sqlite3
from threading import Lock
from time import monotonic
from weakref import WeakValueDictionary

from errors import ToolError
from learning_services.application import Application
from storage.workspace import WorkspaceRepository
from .auth_service import WORKSPACE
from .backup import ISOLATED_MARKER
from .workspace_layout import databases, ready


class WorkspaceReadiness:
    """Rotate bounded storage checks without masking a failed batch."""

    def __init__(self, identity_ready, next_batch, batch_ready, *, clock=monotonic, batch_size=16):
        self.identity_ready = identity_ready
        self.next_batch = next_batch
        self.batch_ready = batch_ready
        self.clock = clock
        self.batch_size = batch_size
        self._lock = Lock()
        self._after = ""
        self._expires = 0
        self._completed_sweep = False
        self._previous_failed = self._cycle_failed = False

    def _is_ready(self):
        return self._completed_sweep and not (self._previous_failed or self._cycle_failed)

    def _restart_sweep(self):
        self._completed_sweep = False
        self._cycle_failed = False
        self._after = ""

    def check(self):
        with self._lock:
            now = self.clock()
            if now < self._expires:
                return self._is_ready()
            try:
                if not self.identity_ready():
                    self._restart_sweep()
                    return False
                keys = self.next_batch(self._after, self.batch_size)
                if keys:
                    self._cycle_failed |= not self.batch_ready(keys)
            except (sqlite3.Error, OSError, ValueError):
                self._restart_sweep()
                return False
            if len(keys) < self.batch_size:
                self._after = ""
                self._completed_sweep = True
                self._previous_failed, self._cycle_failed = self._cycle_failed, False
            else:
                self._after = keys[-1]
            self._expires = now + (10 if self._completed_sweep else 1)
            return self._is_ready()


class WorkspaceRegistry:
    def __init__(self, root, provider=None, *, call_limit=25, token_limit=250_000, prices=None):
        self.root = Path(root).absolute()
        if self.root.resolve() != self.root:
            raise ValueError("Workspace root must be a physical path")
        self.provider, self.prices = provider, prices
        self.call_limit, self.token_limit = call_limit, token_limit
        self.repositories = WeakValueDictionary()
        self.cache = OrderedDict()
        self.lock = Lock()

    def path(self, key):
        if not WORKSPACE.fullmatch(key):
            raise ValueError("Invalid workspace key")
        path = self.root / key
        databases(path)
        return path

    def provision(self, key):
        path = self.path(key)
        # A new key must never claim an existing directory.
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.mkdir(mode=0o700)
        self.repair(key)

    def repair(self, key):
        with WorkspaceRepository(self.path(key)).open():
            pass
        if not self.ready([key]):
            raise ValueError("The learning databases could not be opened")

    def prepare_existing(self, keys):
        for key in keys:
            path = self.path(key)
            if not all(file.is_file() for file in databases(path)):
                raise ValueError("The assigned learning databases are missing")
            with WorkspaceRepository(path, create=False).open():
                pass

    def unprepared(self, keys):
        pending = []
        for key in keys:
            path = self.path(key)
            if not all(file.is_file() for file in databases(path)):
                raise ValueError("The assigned learning databases are missing")
            try:
                with WorkspaceRepository(path, create=False, prepared_only=True).open():
                    pass
            except ToolError as error:
                if error.code != "E_STORAGE":
                    raise
                pending.append(key)
        return pending

    def ready(self, keys, *, prepared_only=False):
        try:
            return ready((self.path(key) for key in keys), prepared_only=prepared_only)
        except ValueError:
            return False

    def application(self, key, quota):
        path = self.path(key)
        if not all(file.is_file() for file in databases(path)):
            raise ValueError("The assigned learning databases are missing")
        with self.lock:
            marker = path / ISOLATED_MARKER
            provider = self.provider if not (marker.exists() or marker.is_symlink()) else None
            cache_key = (key, quota, provider is not None)
            if cache_key not in self.cache:
                repo = self.repositories.get(key)
                if repo is None:
                    repo = self.repositories[key] = WorkspaceRepository(path, create=False, prepared_only=True)
                unlimited = quota == "unlimited"
                self.cache[cache_key] = Application(
                    path, provider, call_limit=None if unlimited else self.call_limit,
                    token_limit=None if unlimited else self.token_limit, prices=self.prices, repository=repo)
                if len(self.cache) > 32:
                    self.cache.popitem(last=False)
            self.cache.move_to_end(cache_key)
            return self.cache[cache_key]
