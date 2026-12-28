import hashlib
import io

import pytest

from app.storage import LocalStorage, StorageError, StoredObjectNotFoundError


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "root")


def files_in(storage):
    return [p for p in storage._root.rglob("*") if p.is_file()]


def test_save_open_delete_roundtrip(storage):
    data = b"x" * 200_000
    stored = storage.save("documents/a", io.BytesIO(data))
    assert (stored.size_bytes, stored.sha256) == (len(data), hashlib.sha256(data).hexdigest())
    with storage.open("documents/a") as f:
        assert f.read() == data
    assert storage.delete("documents/a") is True
    assert storage.delete("documents/a") is False  # idempotent


def test_open_missing_object(storage):
    with pytest.raises(StoredObjectNotFoundError):
        storage.open("documents/none")


@pytest.mark.parametrize("key", ["../evil", "documents/../../evil", "", ".", "/etc/passwd"])
def test_keys_cannot_escape_root(storage, tmp_path, key):
    with pytest.raises(StorageError):
        storage.save(key, io.BytesIO(b"x"))
    assert not (tmp_path / "evil").exists()


def test_existing_object_is_never_overwritten(storage):
    storage.save("k", io.BytesIO(b"first"))
    with pytest.raises(StorageError):
        storage.save("k", io.BytesIO(b"second"))
    with storage.open("k") as f:
        assert f.read() == b"first"


def test_interrupted_write_leaves_no_files(storage):
    class Broken(io.BytesIO):
        calls = 0

        def read(self, *_):
            self.calls += 1
            if self.calls > 1:
                raise OSError("disk detached at /secret/path")
            return b"partial"

    with pytest.raises(StorageError) as err:
        storage.save("documents/a", Broken())
    assert "/secret/path" not in str(err.value)
    assert files_in(storage) == []
