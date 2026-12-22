"""A diagram file that carries program code is not handed to the diagram viewers."""

import json

import pytest
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import RequestFactory

from apps.diagram_guard import runs_code, withhold_active_diagrams

FLOW = "flowchart LR\n  A[one] --> B[two]\n"
ACTIVE = [
    "<img src=x onerror=f()>",
    "<b\nonmouseover\n=f()>x</b>",
    "&lt;img src=x onerror=f()&gt;",
    FLOW + '  click A href "java\tscript:f()"',
    FLOW + '  click A call f("x")',
    FLOW + "  click A f",
    'digraph { a [URL="javascript:f()"] }',
]
ORDINARY = [
    FLOW,
    "flowchart TD\n A[line<br/>break] <--> B{x < y?}\n C[<b>bold</b>]",
    FLOW + '  click A href "https://scitex.ai/" _blank',
    "classDiagram\n class S~T~{\n  <<interface>>\n }\n S <|-- C",
    'digraph g { a -> b [label="on time"] }',
]


def _get(text, path, *, raw=False, stream=False, query=""):
    @withhold_active_diagrams
    def view(request, file_path):
        if stream:
            return StreamingHttpResponse([text.encode()], content_type="text/plain")
        if raw:
            return HttpResponse(text, content_type="text/plain")
        return JsonResponse({"success": True, "content": text})

    return view(RequestFactory().get("/x/" + query), file_path=path)


@pytest.mark.parametrize("text", ACTIVE)
def test_a_diagram_with_program_code_is_recognised(text):
    # Arrange
    diagram = text
    # Act
    active = runs_code(diagram)
    # Assert
    assert active


@pytest.mark.parametrize("text", ORDINARY)
def test_an_ordinary_diagram_passes(text):
    # Arrange
    diagram = text
    # Act
    active = runs_code(diagram)
    # Assert
    assert not active


@pytest.mark.parametrize("how", [{}, {"raw": True}, {"stream": True}])
def test_a_withheld_diagram_has_no_content_and_no_error_code(how):
    # Arrange: an error code would make a cached viewer print the file's name.
    text = ACTIVE[0]
    # Act
    response = _get(text, "a/b.MMD", **how)
    answer = json.loads(response.content)
    # Assert
    assert (response.status_code, answer["success"], "content" in answer) == (
        200,
        False,
        False,
    )


def test_an_ordinary_diagram_is_answered_unchanged_when_streamed():
    # Arrange
    text = ORDINARY[1]
    # Act
    response = _get(text, "a/b.mmd", stream=True)
    # Assert
    assert b"".join(response.streaming_content).decode() == text


@pytest.mark.parametrize(
    "path,query", [("notes.html", ""), ("a.mmd", "?download=true")]
)
def test_other_files_and_downloads_are_not_touched(path, query):
    # Arrange
    text = ACTIVE[0]
    # Act
    response = _get(text, path, raw=True, query=query)
    # Assert
    assert response.content.decode() == text
