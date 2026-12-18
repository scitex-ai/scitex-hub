"""Concurrent uploads with matching names must keep both attachments intact."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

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
