"""The whole chain: table, paragraph, a real compile, the marks Live Paper reads.

On 2026-12-25 a student had a PDF with every number right and none of them linked
with its source: the paragraph held typed digits. Here the real scitex-writer
compiles her kind of paper, and the real Live Paper reader counts the marks.

It needs a TeX: ``latexmk``, or the Writer's own image with apptainer
(``SCITEX_WRITER_TEXLIVE_APPTAINER_SIF``). Without one it is skipped, and
``test_every_number_of_the_paragraph_is_linked_with_its_source`` holds the part
before the compile.
"""

import os
import re
import shutil
from pathlib import Path

import pytest
from django.conf import settings

from tests.apps.llm_app.test_small_tools_names_and_language import needs_japanese
from tests.apps.llm_app.test_small_tools_research import (  # noqa: F401 (fixture)
    COMPARE,
    WRITE,
    _paragraph,
    listed_ai,
)

pytestmark = pytest.mark.django_db(transaction=True)

IMAGE = "SCITEX_WRITER_TEXLIVE_APPTAINER_SIF"


def _missing() -> str:
    """What the Writer's compile needs and this machine lacks; "" = nothing."""
    if not shutil.which("yq"):
        return "yq"
    if shutil.which("latexmk"):
        return ""
    image = (
        os.environ.get(IMAGE) or Path.home() / ".scitex/writer/containers/texlive.sif"
    )
    if shutil.which("apptainer") and Path(image).is_file():
        return ""
    return f"latexmk, or apptainer with an image ({IMAGE})"


@pytest.fixture
def tex():
    if missing := _missing():
        pytest.skip(f"no compile on this machine: {missing} is missing")


def _compiled(person) -> tuple[dict, Path]:
    """The person's paper, compiled by the real Writer with the project's store."""
    import scitex_writer
    from scitex_writer.compile import ClaimsStore

    tenant = settings.SCITEX_STORE_TENANT_SECRETS[str(person.user.pk)]
    store = ClaimsStore(
        dsn=tenant["dsn"], project_scope=tenant["projects"][str(person.project.pk)]
    )
    workspace = person.root / ".scitex/writer"
    # A developer's machine may be stricter for his own papers; the Hub is not.
    with open(workspace / "config.yaml", "a", encoding="utf-8") as config:
        config.write('\nmedia_provenance:\n  level: "off"\n')
    done = scitex_writer.compile.manuscript(
        str(workspace), no_diff=True, quiet=True, timeout=400, claims_store=store
    )
    return done, workspace / "01_manuscript/manuscript.pdf"


@pytest.mark.parametrize(
    "order",
    [
        pytest.param(WRITE, id="ja", marks=needs_japanese),
        pytest.param("結果を英語で論文に書いて", id="en"),
    ],
)
def test_live_paper_finds_every_number_of_the_paragraph(tex, listed_ai, order):  # noqa: F811
    # Arrange
    from pypdf import PdfReader
    from scitex_live_paper._pdf_anchors import read_pdf_sidecar

    with listed_ai() as (_model, person):
        person.ask(COMPARE)
        person.ask(order)
        linked = re.findall(r"\\vclaim\{([^}]*)\}", _paragraph(person))
        # Act
        done, pdf = _compiled(person)
        _path, marks, _constants = read_pdf_sidecar(pdf.parent, pdf)
        printed = "".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
    whole = "".join(printed.split())
    # Assert: every number has its mark, and no letter of the sentence was lost.
    assert (
        len(linked),
        sorted(set(linked) - set(marks)),
        "により比較した" in whole or "wascompared" in whole,
    ) == (11, [], True), done.get("error")


# EOF
