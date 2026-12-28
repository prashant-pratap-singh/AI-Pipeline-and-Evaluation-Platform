"""Object-storage interface. Keys are opaque, server-generated strings (never user input)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO


class StorageError(Exception):
    """The storage backend could not complete an operation."""


class StoredObjectNotFoundError(StorageError):
    """No object exists for the key."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    size_bytes: int
    sha256: str  # computed from the bytes actually written, so callers can verify integrity


class Storage(ABC):
    @abstractmethod
    def save(self, key: str, source: BinaryIO) -> StoredObject:
        """Write all of `source` atomically: afterwards the object is complete or absent."""

    @abstractmethod
    def open(self, key: str) -> BinaryIO:
        """Open for reading. Raises StoredObjectNotFoundError if absent."""

    @abstractmethod
    def delete(self, key: str) -> bool:
        """Delete if present. Idempotent; returns whether an object was removed."""
