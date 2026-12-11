import pytest

from apps.infra.llm_app.views.chat_prompt import _owned_project_slug


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("seri-survey-demo", "seri-survey-demo"),
        ("operator/seri-survey-demo", "seri-survey-demo"),
        ("another-user/seri-survey-demo", ""),
        ("operator/more/seri-survey-demo", ""),
        ("operator/", ""),
        (None, ""),
    ],
)
def test_chat_accepts_bare_and_owned_canonical_project_slugs(reference, expected):
    assert _owned_project_slug(reference, "operator") == expected


def test_canonical_chat_project_uses_signed_in_owner(monkeypatch):
    from types import SimpleNamespace

    from asgiref.sync import async_to_sync

    from apps.infra.llm_app.views.chat_prompt import _inject_project_root
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.filesystem import paths

    user = SimpleNamespace(username="operator")
    project = object()
    lookups = []

    def find(**fields):
        lookups.append(fields)
        return SimpleNamespace(first=lambda: project)

    monkeypatch.setattr(Project.objects, "filter", find)
    monkeypatch.setattr(paths, "get_project_root_path", lambda *_: "/fixture/seri")
    inject = async_to_sync(_inject_project_root)

    observed = [
        inject("Guide", user, "operator/seri-survey-demo"),
        inject("Guide", user, "another-user/seri-survey-demo"),
    ]
    assert "Project root path: /fixture/seri" in observed[0]
    assert observed[1] == "Guide"
    assert lookups == [{"owner": user, "slug": "seri-survey-demo"}]
