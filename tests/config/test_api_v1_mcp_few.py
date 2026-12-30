"""``/api/v1/mcp/few``: a few tools, a search, and what runs a found tool.

Real users, real API keys, the real URLconf; nothing is mocked.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.middleware_file_changes import _may_write, _project_ref

pytestmark = pytest.mark.django_db

WHOLE, FEW = "/api/v1/mcp", "/api/v1/mcp/few"


class Caller:
    def __init__(self, scopes):
        user = User.objects.create_user(f"few-{len(scopes)}-{scopes[0][:3]}")
        _row, self.key = APIKey.create_key(user, "agent", scopes=scopes)

    def rpc(self, method, params=None, path=FEW) -> dict:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return (
            Client()
            .post(
                path,
                json.dumps(body),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {self.key}",
            )
            .json()
        )

    def tools(self, path=FEW) -> list[dict]:
        return self.rpc("tools/list", path=path)["result"]["tools"]

    def call(self, name, arguments) -> dict:
        said = self.rpc("tools/call", {"name": name, "arguments": arguments})
        return said["result"]


@pytest.fixture
def everything():
    return Caller(["*"])


@pytest.fixture
def reader():
    return Caller(["*:read"])


def test_the_list_is_short(everything):
    # Arrange
    path = FEW
    # Act
    names = [tool["name"] for tool in everything.tools(path)]
    # Assert
    assert names == [
        "hub_projects_list",
        "hub_projects_create",
        "hub_files_list",
        "hub_files_get",
        "hub_files_create",
        "hub_files_update",
        "find_tools",
        "use_reading_tool",
        "use_tool",
    ]


def test_the_whole_list_is_still_there(everything):
    # Arrange
    names = {tool["name"] for tool in everything.tools(WHOLE)}
    # Act
    more = {"stats_tests_run", "hub_reviews_list", "scholar_papers_list"}
    # Assert
    assert (more <= names, "find_tools" in names) == (True, False)


def test_a_key_that_reads_is_not_shown_what_changes(reader):
    # Arrange
    tools = reader.tools()
    # Act
    changing = [t["name"] for t in tools if not t["annotations"]["readOnlyHint"]]
    # Assert
    assert changing == []


def test_the_search_gives_what_a_call_needs(everything):
    # Arrange
    want = {"want": "find published studies"}
    # Act
    body = everything.call("find_tools", want)["structuredContent"]
    tool = next(t for t in body["tools"] if t["name"] == "scholar_papers_list")
    # Assert
    assert ("properties" in tool["arguments"], tool["run_with"], tool["about"]) == (
        True,
        "use_reading_tool",
        ["citation"],
    )


def test_the_search_finds_only_what_the_key_may_use(reader):
    # Arrange
    want = {"want": "delete a file"}
    # Act
    body = reader.call("find_tools", want)["structuredContent"]
    # Assert
    assert [t["name"] for t in body["tools"] if t["name"] == "hub_files_delete"] == []


def test_a_found_tool_runs_as_at_the_whole_address(everything):
    # Arrange
    call = {"name": "hub_projects_validate", "arguments": {"name": "my-study"}}
    # Act
    here = everything.call("use_reading_tool", call)["structuredContent"]
    there = everything.rpc("tools/call", call, path=WHOLE)["result"]
    # Assert
    assert here == there["structuredContent"]


def test_the_reading_tool_changes_nothing(everything):
    # Arrange
    call = {"name": "hub_projects_create", "arguments": {"name": "never"}}
    # Act
    said = everything.call("use_reading_tool", call)
    # Assert
    assert (said["isError"], "use_tool" in said["structuredContent"]["error"]) == (
        True,
        True,
    )


def test_a_tool_outside_the_key_is_refused_by_the_same_rule(reader):
    # Arrange
    call = {"name": "hub_projects_create", "arguments": {"name": "never"}}
    # Act
    said = reader.call("use_tool", call)
    # Assert
    assert said["structuredContent"]["code"] == "api.insufficient_scope"


def test_a_call_that_names_no_tool_is_told_so(everything):
    # Arrange
    call = {"arguments": {}}
    # Act
    said = everything.call("use_tool", call)
    # Assert
    assert said["isError"] is True


def test_the_client_is_told_how_to_find_the_others(everything):
    # Arrange
    method = "initialize"
    # Act
    said = everything.rpc(method)["result"]
    # Assert
    assert "find_tools" in said["instructions"]


def test_the_files_pane_hears_of_a_change_through_use_tool(rf):
    # Arrange
    from apps.infra.project_app.middleware_file_changes import _body

    call = {
        "name": "use_tool",
        "arguments": {
            "name": "hub_files_create",
            "arguments": {"project": "me/lab", "path": "a.txt"},
        },
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
    request = rf.post(FEW, json.dumps(body), content_type="application/json")
    # Act
    read = _body(request)
    # Assert
    assert (_project_ref(request, read), _may_write(request, read)) == ("me/lab", True)


# EOF
