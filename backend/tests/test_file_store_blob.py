"""Blob Storage container setup at startup.

A storage account answered "create container" for the container that was already there with
404 ResourceNotFound (not 409 ResourceExists), and the backend refused to start. Azure is never
called here: BlobServiceClient is replaced by a stand-in.
"""
import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

from app.services import file_store


class FakeContainer:
    def __init__(self, exists_answers, create_error=None):
        self.exists_answers = list(exists_answers)
        self.create_error = create_error
        self.create_calls = 0

    def exists(self):
        return self.exists_answers.pop(0)

    def create_container(self):
        self.create_calls += 1
        if self.create_error:
            raise self.create_error


@pytest.fixture
def blob(monkeypatch):
    import azure.storage.blob as blob_module

    holder = {}

    class FakeService:
        @classmethod
        def from_connection_string(cls, _cs):
            return cls()

        def get_container_client(self, _name):
            return holder["container"]

    monkeypatch.setattr(blob_module, "BlobServiceClient", FakeService)
    monkeypatch.setattr(file_store.settings, "AZURE_STORAGE_CONNECTION_STRING", "fake")
    monkeypatch.setattr(file_store, "_container", None)
    return holder


def test_existing_container_is_used_without_create(blob):
    # This account answers create with 404 for an existing container: create must not be called.
    blob["container"] = FakeContainer([True], ResourceNotFoundError("The specified resource does not exist."))
    assert file_store._blob_container() is blob["container"]
    assert blob["container"].create_calls == 0


def test_missing_container_is_created(blob):
    blob["container"] = FakeContainer([False])
    assert file_store._blob_container() is blob["container"]
    assert blob["container"].create_calls == 1


def test_created_meanwhile_by_another_process(blob):
    blob["container"] = FakeContainer([False, True], ResourceExistsError("exists"))
    assert file_store._blob_container() is blob["container"]


def test_real_failure_still_stops_startup(blob):
    blob["container"] = FakeContainer([False, False], ResourceNotFoundError("no such account"))
    with pytest.raises(ResourceNotFoundError):
        file_store._blob_container()
