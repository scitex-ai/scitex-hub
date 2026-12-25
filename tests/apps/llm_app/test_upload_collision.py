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

    def concurrent_link(staged, path):
        # Both requests have selected the first free suffix before either claims it.
        if Path(path).name == "sample_1.csv":
            ready.wait(timeout=5)
        return os.link(staged, path)

    monkeypatch.setattr(upload, "link", concurrent_link)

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

    def interleaved_link(staged, path):
        # Complete a second request just before the copy claims its destination.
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
        return os.link(staged, path)

    monkeypatch.setattr(upload, "link", interleaved_link)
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


@pytest.mark.parametrize("failure", ["upload", "copy", "metadata"])
def test_interrupted_download_never_exposes_partial_file(
    tmp_path, settings, monkeypatch, failure
):
    settings.BASE_DIR = tmp_path
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)
    user = SimpleNamespace(username="reader", is_authenticated=True)
    downloads = tmp_path / "data/users/reader/downloads"
    downloads.mkdir(parents=True)
    existing = downloads / "sample.csv"
    existing.write_bytes(b"existing")
    observed = []

    def interrupt():
        observed.append((downloads / "sample_1.csv").exists())
        raise OSError("simulated interruption")

    if failure == "upload":
        request = RequestFactory().post(
            "/apps/llm/api/upload/",
            {"files": SimpleUploadedFile("sample.csv", b"content")},
        )

        def chunks():
            yield b"partial"
            interrupt()

        monkeypatch.setattr(request.FILES["files"], "chunks", chunks)
        save = upload.api_upload_files
    else:
        source = downloads.parent / "proj/sample.csv"
        source.parent.mkdir()
        source.write_bytes(b"content")
        request = RequestFactory().post(
            "/apps/llm/api/copy-files/",
            {"paths": ["sample.csv"]},
            content_type="application/json",
        )

        def partial_copy(src, dst):
            dst.write(src.read(2))
            interrupt()

        if failure == "copy":
            monkeypatch.setattr(shutil, "copyfileobj", partial_copy)
        else:
            monkeypatch.setattr(shutil, "copystat", lambda *args: interrupt())
        save = upload.api_copy_project_files

    request.user = user
    with pytest.raises(OSError, match="simulated interruption"):
        save(request)
    assert existing.read_bytes() == b"existing"
    assert list(downloads.iterdir()) == [existing]
    assert observed == [False]


def test_failed_final_link_leaves_name_available_for_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(upload, "_get_downloads_dir", lambda user: tmp_path)
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)

    def save():
        request = RequestFactory().post(
            "/apps/llm/api/upload/",
            {"files": SimpleUploadedFile("retry.csv", b"complete")},
        )
        request.user = SimpleNamespace(is_authenticated=True)
        return upload.api_upload_files(request)

    def fail_link(staged, dest):
        assert staged.read_bytes() == b"complete"
        assert not dest.exists()
        raise OSError("link unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(upload, "link", fail_link)
        with pytest.raises(OSError, match="link unavailable"):
            save()
    assert not list(tmp_path.iterdir())
    target = tmp_path / "retry.csv"
    assert json.loads(save().content)["paths"] == [str(target)]
    assert target.read_bytes() == b"complete"
    assert list(tmp_path.iterdir()) == [target]
