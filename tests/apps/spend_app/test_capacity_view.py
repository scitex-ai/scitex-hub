from types import SimpleNamespace

import pytest
from django.http import Http404
from django.urls import resolve

from apps.infra.spend_app import capacity_view

URL = "/accounts/settings/spend/api-capacity/"


@pytest.mark.parametrize(
    ("env", "staff", "active"),
    [("prod", True, True), ("dev", False, True), ("dev", True, False)],
)
def test_private_to_authorized_development_users(rf, monkeypatch, env, staff, active):
    monkeypatch.setenv("SCITEX_HUB_ENV", env)
    req = rf.get(URL)
    req.user = SimpleNamespace(is_authenticated=True, is_staff=staff, is_active=active)
    with pytest.raises(Http404):
        resolve(URL).func(req)


@pytest.mark.django_db
def test_capacity_page(rf, monkeypatch):
    monkeypatch.setenv("SCITEX_HUB_ENV", "dev")
    req = rf.get(URL, {"workers": "1", "rate": "5"})
    req.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)
    response = resolve(URL).func(req)
    assert "no-store" in response["Cache-Control"]
    page = response.content.decode()
    assert page.count('data-timing="stats.tests.run"') == 3
    assert page.count('data-timing="figrecipe.figures.render"') == 3
    assert "初回の処理時間" in page
    assert "処理能力を超過" in page
    assert "該当する利用記録はありません" in page
    monkeypatch.setattr(
        capacity_view,
        "usage",
        lambda: [{"operation_id": "test.op", "records": 17, "rated": 0.01}],
    )
    page = resolve(URL).func(req).content.decode()
    assert "test.op" in page and "0.010000" in page
    req.GET = {"workers": "9999"}
    assert resolve(URL).func(req).status_code == 400


@pytest.mark.django_db
def test_designated_viewer_is_scoped_to_the_dev_dashboard(rf, monkeypatch):
    monkeypatch.setenv("SCITEX_HUB_CAPACITY_VIEWER_ID", "27")
    monkeypatch.setenv("SCITEX_HUB_ENV", "dev")
    req = rf.get(URL)
    req.user = SimpleNamespace(
        is_staff=False, is_active=True, is_authenticated=True, pk=27
    )
    view = resolve(URL).func
    assert view(req).status_code == 200
    req.user.pk = 28
    with pytest.raises(Http404):
        view(req)
    req.user.pk = 27
    monkeypatch.setenv("SCITEX_HUB_ENV", "prod")
    with pytest.raises(Http404):
        view(req)


def test_signed_out_viewers_return_to_the_scenario_after_normal_login(rf, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from django.contrib.auth.models import AnonymousUser

    req = rf.get(URL, {"workers": "2", "rate": "5"})
    req.user = AnonymousUser()
    view = resolve(URL).func
    monkeypatch.setenv("SCITEX_HUB_ENV", "dev")
    response = view(req)
    assert response.status_code == 302
    target = urlsplit(response.url)
    assert target.path == "/auth/login/"
    assert parse_qs(target.query) == {"next": [req.get_full_path()]}
    assert "no-store" in response["Cache-Control"]
    monkeypatch.setenv("SCITEX_HUB_ENV", "prod")
    with pytest.raises(Http404):
        view(req)
