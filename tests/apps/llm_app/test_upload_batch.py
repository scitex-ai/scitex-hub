"""Failed chat file batches must not leave earlier attachments behind."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory

from apps.infra.llm_app.views import upload
from apps.infra.spend_app import decorators


@pytest.fixture(params=["upload", "copy"])
def batch(request, settings, tmp_path, monkeypatch):
    settings.BASE_DIR = tmp_path
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)
    root = tmp_path / "data/users/reader"
    downloads = root / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "first.csv").write_bytes(b"existing")
    files = {"first.csv": b"first", "second.csv": b"second"}
    if request.param == "upload":
        req = RequestFactory().post(
            "/apps/llm/api/upload/",
            {"files": [SimpleUploadedFile(name, data) for name, data in files.items()]},
        )
        save = upload.api_upload_files
    else:
        project = root / "proj"
        project.mkdir()
        for name, data in files.items():
            (project / name).write_bytes(data)
        req = RequestFactory().post(
            "/apps/llm/api/copy-files/",
            {"paths": list(files)},
            content_type="application/json",
        )
        save = upload.api_copy_project_files
    req.user = SimpleNamespace(username="reader", is_authenticated=True)
    return req, save, downloads


def test_second_write_failure_never_exposes_first(batch, monkeypatch):
    request, save, downloads = batch
    observed = []
    original = Path.open

    def interrupt(path, mode="r", *args, **kwargs):
        if mode == "xb" and path.is_relative_to(downloads):
            observed.append((downloads / "first_1.csv").exists())
            if len(observed) == 2:
                raise OSError("write interrupted")
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", interrupt)
    with pytest.raises(OSError, match="write interrupted"):
        save(request)
    assert observed == [False, False]
    assert list(downloads.iterdir()) == [downloads / "first.csv"]


@pytest.mark.parametrize("replace", [False, True])
def test_second_link_failure_preserves_unrelated_files(batch, monkeypatch, replace):
    request, save, downloads = batch
    first = downloads / "first_1.csv"

    def interrupt(staged, dest):
        if dest.name == "second.csv":
            if replace:
                first.unlink()
                first.write_bytes(b"replacement")
            raise OSError("link interrupted")
        os.link(staged, dest)

    monkeypatch.setattr(upload, "link", interrupt)
    with pytest.raises(OSError, match="link interrupted"):
        save(request)
    expected = {"first.csv": b"existing"}
    if replace:
        expected[first.name] = b"replacement"
    assert {p.name: p.read_bytes() for p in downloads.iterdir()} == expected


def test_batch_success_preserves_order(batch):
    request, save, downloads = batch
    paths = [Path(p) for p in json.loads(save(request).content)["paths"]]
    assert paths == [downloads / "first_1.csv", downloads / "second.csv"]
    assert [p.read_bytes() for p in paths] == [b"first", b"second"]
    assert (downloads / "first.csv").read_bytes() == b"existing"


def test_missing_project_file_rejects_whole_copy(tmp_path, settings, monkeypatch):
    settings.BASE_DIR = tmp_path
    monkeypatch.setattr(decorators.gate, "require_storage_write", lambda *a, **kw: None)
    root = tmp_path / "data/users/reader"
    project = root / "proj"
    project.mkdir(parents=True)
    (project / "first.csv").write_bytes(b"first")
    req = RequestFactory().post(
        "/apps/llm/api/copy-files/",
        {"paths": ["first.csv", "missing.csv"]},
        content_type="application/json",
    )
    req.user = SimpleNamespace(username="reader", is_authenticated=True)
    assert upload.api_copy_project_files(req).status_code == 400
    assert not list((root / "downloads").iterdir())
