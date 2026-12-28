import hashlib
import os
import uuid
from pathlib import Path
from typing import BinaryIO

from app.storage.base import Storage, StorageError, StoredObject, StoredObjectNotFoundError

_BLOCK = 64 * 1024


class LocalStorage(Storage):
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        # Defence in depth: keys are server-generated, but never let one escape the root.
        if path == self._root or not path.is_relative_to(self._root):
            raise StorageError("Invalid storage key")
        return path

    def save(self, key: str, source: BinaryIO) -> StoredObject:
        target = self._path(key)
        temp = target.with_name(f".{uuid.uuid4().hex}.tmp")
        digest, size = hashlib.sha256(), 0
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise StorageError("Storage key already exists")
            with temp.open("xb") as out:
                while block := source.read(_BLOCK):
                    out.write(block)
                    digest.update(block)
                    size += len(block)
                out.flush()
                os.fsync(out.fileno())
            temp.replace(target)  # atomic on the same filesystem
        except OSError as exc:
            raise StorageError("Could not write object") from exc
        finally:
            temp.unlink(missing_ok=True)
        return StoredObject(key=key, size_bytes=size, sha256=digest.hexdigest())

    def open(self, key: str) -> BinaryIO:
        try:
            return self._path(key).open("rb")
        except FileNotFoundError as exc:
            raise StoredObjectNotFoundError("Stored object is missing") from exc
        except OSError as exc:
            raise StorageError("Could not read object") from exc

    def delete(self, key: str) -> bool:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise StorageError("Could not delete object") from exc
        return True
