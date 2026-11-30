"""Workspace-scoped store lifetime used by application commands."""
from typing import ContextManager, Protocol, TypeVar

StoreT = TypeVar("StoreT", covariant=True)


class WorkspaceAccess(Protocol[StoreT]):
    def open(self) -> ContextManager[StoreT]:
        """Enter one serialized operation in the authenticated workspace."""
        ...
