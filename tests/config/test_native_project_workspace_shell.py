from types import SimpleNamespace

import pytest

from apps.infra.project_app.services import project_scope, project_utils
from apps.infra.workspace_app import context_processors


@pytest.mark.parametrize("authorized", [True, False])
def test_file_workspace_uses_the_authorized_url_project(rf, monkeypatch, authorized):
    user = SimpleNamespace(is_authenticated=True)
    selected = SimpleNamespace(id=41)
    last_visited = SimpleNamespace(id=43)
    request = rf.get("/apps/sample/", {"project": "owner/selected"})
    request.user = user

    monkeypatch.setattr(context_processors, "is_workspace_path", lambda _: True)
    monkeypatch.setattr(context_processors, "extract_module_from_path", lambda _: "sample")
    monkeypatch.setattr(context_processors, "get_all_modules", lambda: [])
    monkeypatch.setattr(context_processors, "visible_core_panes", lambda _: [])
    monkeypatch.setattr(context_processors, "_pinned_modules_for_user", lambda *_: [])
    monkeypatch.setattr(project_utils, "get_current_project", lambda _: last_visited)

    def find_accessible_project(request_user, key):
        assert request_user is user
        assert key == "owner/selected"
        return selected if authorized else None

    monkeypatch.setattr(project_scope, "find_accessible_project", find_accessible_project)

    context = context_processors.workspace_context(request)

    assert context["current_project"] is (selected if authorized else None)
    assert context["stx_project_workspace_shell"] == (
        "workspace_app/project_workspace_shell.html" if authorized else ""
    )
