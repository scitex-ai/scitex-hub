"""Concurrent uploads with matching names must keep both attachments intact."""

import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory

from apps.infra.llm_app.views import upload
from apps.infra.spend_app import decorators


def test_same_name_uploads_reserve_distinct_files(tmp_path, monkeypatch):
    monkeypatch.setattr(upload, "_get_downloads_dir", lambda user: tmp_path)
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)
    original = tmp_path / "sample.csv"
    original.write_bytes(b"existing")
    ready = Barrier(2)

    def concurrent_open(path, mode):
        # Both requests have selected the first free suffix before either opens it.
        if Path(path).name == "sample_1.csv":
            ready.wait(timeout=5)
        return open(path, mode)

    monkeypatch.setattr(upload, "open", concurrent_open, raising=False)

    def save(content):
        request = RequestFactory().post(
            "/apps/llm/api/upload/",
            {"files": SimpleUploadedFile("sample.csv", content)},
        )
        request.user = SimpleNamespace(is_authenticated=True)
        response = upload.api_upload_files(request)
        assert response.status_code == 200
        return Path(json.loads(response.content)["paths"][0])

    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(save, [b"first", b"second"]))
    assert {path.name for path in paths} == {"sample_1.csv", "sample_2.csv"}
    assert [path.read_bytes() for path in paths] == [b"first", b"second"]
    assert original.read_bytes() == b"existing"


@pytest.mark.parametrize("other_operation", ["upload", "copy"])
def test_concurrent_project_copy_preserves_both(
    tmp_path, settings, monkeypatch, other_operation
):
    settings.BASE_DIR = tmp_path
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)
    user = SimpleNamespace(username="reader", is_authenticated=True)
    base = tmp_path / "data/users/reader"
    source = base / "proj/lab/sample.csv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"project")
    source.chmod(0o640)
    os.utime(source, (1600000000, 1600000000))
    target = base / "downloads/sample.csv"
    reserved = []

    def interleaved_open(path, mode, *args, **kwargs):
        # Complete a second request just before the copy opens its destination.
        if Path(path) == target and not reserved:
            reserved.append(target)
            if other_operation == "upload":
                incoming = RequestFactory().post(
                    "/apps/llm/api/upload/",
                    {"files": SimpleUploadedFile("sample.csv", b"other")},
                )
                save = upload.api_upload_files
            else:
                other = base / "proj/other/sample.csv"
                other.parent.mkdir()
                other.write_bytes(b"other")
                incoming = RequestFactory().post(
                    "/apps/llm/api/copy-files/",
                    {"paths": ["other/sample.csv"]},
                    content_type="application/json",
                )
                save = upload.api_copy_project_files
            incoming.user = user
            response = save(incoming)
            assert response.status_code == 200
            assert json.loads(response.content)["paths"] == [str(target)]
        return open(path, mode, *args, **kwargs)

    monkeypatch.setattr(shutil, "open", interleaved_open, raising=False)
    monkeypatch.setattr(upload, "open", interleaved_open, raising=False)
    request = RequestFactory().post(
        "/apps/llm/api/copy-files/",
        {"paths": ["lab/sample.csv"]},
        content_type="application/json",
    )
    request.user = user
    response = upload.api_copy_project_files(request)
    assert response.status_code == 200
    copied = Path(json.loads(response.content)["paths"][0])
    assert reserved == [target]
    assert target.read_bytes() == b"other"
    assert copied == target.with_name("sample_1.csv")
    assert copied.read_bytes() == source.read_bytes() == b"project"
    assert copied.stat().st_mode == source.stat().st_mode
    assert copied.stat().st_mtime_ns == source.stat().st_mtime_ns
