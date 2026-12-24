"""The person's paper: a results paragraph with its figure, and taking it out.

The numbers come from the claims registered in the project's Clew store, read
here from the store itself; :mod:`.results_paragraph` refuses any other.
"""

from __future__ import annotations

import json
import logging
import re
from contextlib import contextmanager
from pathlib import Path

from . import results_paragraph as text_of
from . import front_matter, undo
from .front_matter import Front, with_authors, with_title

logger = logging.getLogger(__name__)

SECTION = "01_manuscript/contents/results.tex"
FIGURES = "01_manuscript/contents/figures/caption_and_media"
#: What a claim keeps when only its place in the paper is told to Clew.
_KEPT = (
    "value",
    "context",
    "session_id",
    "output_file",
    "output_hash",
    "source_keys",
)


class CannotWrite(Exception):
    """The paper stays as it is; the text names the reason for :mod:`.words`."""


@contextmanager
def claims_of_project(root, store):
    """scitex-writer's claims bound to this project's store, for this call only."""
    import scitex_clew
    from scitex_writer.compile import ClaimsStore, claims_store_scope

    bound = ClaimsStore(dsn=store.dsn, project_scope=store.project_scope)
    with scitex_clew.project_root(str(root)), claims_store_scope(bound):
        yield


def comparisons(root: Path) -> list[dict]:
    """The comparisons made in the project, the newest first."""
    found = []
    for path in (root / "results").glob("*.json"):
        try:
            if not path.resolve().is_relative_to(root.resolve()):
                continue
            result = json.loads(path.read_text(encoding="utf-8"))
            changed = path.stat().st_mtime
        except (OSError, ValueError):
            continue
        if isinstance(result, dict) and result.get("groups") and result.get("test"):
            found.append((changed, path.stem, result))
    found.sort(key=lambda item: -item[0])
    return [{"name": name, "result": result} for _, name, result in found]


def workspace_of(root: Path) -> Path:
    """The Writer workspace of the project, made when it has none."""
    from apps.infra.project_app.services.writer_workspace_layout import (
        ensure_writer_workspace_at,
        get_writer_workspace_path,
    )

    workspace = get_writer_workspace_path(root)
    if not workspace.resolve().is_relative_to(root.resolve()):
        raise CannotWrite("link")
    if not (workspace / SECTION).is_file():
        try:
            ensure_writer_workspace_at(root)
        except (RuntimeError, OSError) as exc:
            # Its template comes from GitHub, which may be out of reach.
            logger.warning("no paper could be made in %s: %s", root.name, exc)
            raise CannotWrite("no_paper") from exc
    return workspace


#: Parts of the paper the person writes himself.
_CHAPTERS = ("abstract", "introduction", "methods", "results", "discussion")
_OURS = re.compile(r"% >>> results:.*?% <<< results:[^\n]*", re.DOTALL)
_COMMAND = re.compile(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")
#: More English words than a heading or a formula has: a text.
_A_TEXT = 8


def can_be_japanese() -> bool:
    from apps.infra.project_app.services.writer_workspace_layout import (
        typesets_japanese,
    )

    return typesets_japanese()


def has_english_text(root: Path) -> bool:
    """Whether the person's paper already holds English text of his own: not the
    template's stubs, not the paragraphs written here."""
    from apps.infra.project_app.services.writer_workspace_layout import (
        get_writer_workspace_path,
    )

    folder = (get_writer_workspace_path(root) / SECTION).parent
    english = japanese = 0
    for name in _CHAPTERS:
        path = folder / f"{name}.tex"
        try:
            if not path.resolve().is_relative_to(root.resolve()):
                continue
            text = _OURS.sub("", path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        text = re.sub(r"(?<!\\)%.*", "", text)
        text = re.sub(r"^\s*Replace (?:this|with) .*$", "", text, flags=re.MULTILINE)
        text = _COMMAND.sub(" ", text)
        english += len(re.findall(r"\b[A-Za-z]{2,}\b", text))
        japanese += len(re.findall(r"[ぁ-んァ-ヶ一-龯]", text))
    return english >= _A_TEXT and english > japanese


def stands(root: Path, name: str) -> bool:
    """Whether the paragraph of the comparison *name* is in the paper now."""
    from apps.infra.project_app.services.writer_workspace_layout import (
        get_writer_workspace_path,
    )

    section = get_writer_workspace_path(root) / SECTION
    try:
        text = section.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return text_of.without_block(text, name) != text


def _replace(path: Path, content: bytes) -> None:
    from apps.infra.hub_api._files import write_atomically

    if path.is_symlink():
        raise CannotWrite("link")
    write_atomically(path, content)


def _figure_name(folder: Path, slug: str) -> str:
    """``03_<slug>``: the figure's own number again, else the next free one."""
    numbered = re.compile(r"^(\d+)_(.+)\.tex$")
    taken = [m for m in (numbered.match(p.name) for p in folder.glob("*.tex")) if m]
    for match in taken:
        if match[2] == slug:
            return f"{match[1]}_{slug}"
    return f"{max((int(m[1]) for m in taken), default=0) + 1:02d}_{slug}"


#: "95 %" belongs to the method. It is marked as no result where the paper's
#: style knows the mark, so that nobody is asked to register it.
_CONSTANT = r"\ifdefined\noclaim\noclaim{95\%}\else 95\%\fi{}"


def _caption(result: dict, words: dict, language: str) -> str:
    if language == "ja":
        measure = text_of.escaped(words.get(result.get("value") or "", "") or "値")
        groups = text_of.escaped("、".join(words[g["name"]] for g in result["groups"]))
        return (
            f"\\caption{{\\textbf{{群ごとの{measure}。}}\\\\\n"
            f"\\smallskip\n点：各群（{groups}）の個々の値。箱：中央値と四分位範囲。"
            "黒：平均とその" + _CONSTANT + "信頼区間。\n}\n"
        )
    measure = words.get(result.get("value") or "", "") or "values"
    if measure != result.get("value"):
        measure = measure[0].upper() + measure[1:]
    groups = text_of.escaped(", ".join(words[g["name"]] for g in result["groups"]))
    return (
        f"\\caption{{\\textbf{{{text_of.escaped(measure)} by group.}}\\\\\n"
        f"\\smallskip\nPoints: single values of each group ({groups}). Box: median "
        "and quartiles. Black: mean with its " + _CONSTANT + " confidence "
        "interval.\n}\n"
    )


def _add_figure(
    root: Path, workspace: Path, slug: str, result: dict, words, language: str
) -> str:
    """Put the comparison's figure into the paper; its LaTeX label ("" = none)."""
    image = root / "figures" / f"{slug}.png"
    if not image.is_file() or not image.resolve().is_relative_to(root.resolve()):
        return ""
    folder = workspace / FIGURES
    folder.mkdir(parents=True, exist_ok=True)
    name = _figure_name(folder, slug)
    _replace(folder / f"{name}.png", image.read_bytes())
    caption = f"{_caption(result, words, language)}\\label{{fig:{name}}}\n"
    _replace(folder / f"{name}.tex", caption.encode("utf-8"))
    return f"fig:{name}"


def write_results(
    root: Path, store, comparison: dict, given_words: dict, language: str = "en"
) -> dict:
    """Write the comparison's paragraph and figure into the paper's Results."""
    from apps.workspace.writer_app.services.compiler import get_paper_claims

    if store is None:
        raise CannotWrite("no_store")
    slug, result = comparison["name"], comparison["result"]
    words = text_of.words_for(result, given_words, language)
    workspace = workspace_of(root)
    section = workspace / SECTION
    with claims_of_project(root, store):
        paper_claims = get_paper_claims()
        claims = paper_claims.load(workspace)
        # First without the figure: a missing claim must leave no figure behind.
        text_of.paragraph(slug, result, claims, words, "", language)
        label = _add_figure(root, workspace, slug, result, words, language)
        text, used = text_of.paragraph(slug, result, claims, words, label, language)
        block = text_of.block(slug, text, used)
        before = section.read_text(encoding="utf-8")
        after = text_of.with_block(before, slug, block)
        _change(root, section, before, after)
        line = after[: after.index(text)].count("\n") + 1
        _say_where(paper_claims, workspace, claims, used, line)
        paper_claims.render(str(workspace))
    return {
        "text": text_of.as_read(text, claims),
        "language": language,
        "changed": after != before,
        "file": section.relative_to(root).as_posix(),
        "values": [str(claims[c]["value"]["value"]) for c in used],
    }


def write_given(root: Path, sentence: str, message: str) -> dict:
    """Write the person's own sentence, marked as his and not calculated."""
    text = text_of.given_paragraph(sentence, message)
    section = workspace_of(root) / SECTION
    before = section.read_text(encoding="utf-8")
    after = text_of.with_block(before, "given", text_of.block("given", text))
    _change(root, section, before, after)
    return {"text": text, "file": section.relative_to(root).as_posix()}


def _say_where(
    paper_claims, workspace: Path, claims: dict, used: list[str], line: int
) -> None:
    """Tell Clew at which line of the paper each number stands now."""
    placed = [
        {
            "claim_id": claim_id,
            "claim_type": claims[claim_id].get("type") or "value",
            **{k: claims[claim_id][k] for k in _KEPT if claims[claim_id].get(k)},
            "value": text_of.typeset(claims[claim_id]["value"]),
            "tex_file": SECTION,
            "line_number": line,
        }
        for claim_id in used
    ]
    paper_claims.add_many(str(workspace), placed)


def remove_results(root: Path) -> bool:
    """Take every paragraph written here out of the Results; whether one was there."""
    section = workspace_of(root) / SECTION
    before = after = section.read_text(encoding="utf-8")
    for name in [c["name"] for c in comparisons(root)] + ["given"]:
        after = text_of.without_block(after, name)
    _change(root, section, before, after)
    return after != before


def put_back(root: Path, store) -> dict | None:
    """The paragraphs as before the last change; None when there is none to undo.

    ``texts``: what stands there now, as a reader sees it.
    """
    from apps.workspace.writer_app.services.compiler import get_paper_claims

    kept = undo.kept(root)
    workspace = workspace_of(root)
    section = workspace / SECTION
    before = section.read_text(encoding="utf-8")
    after = undo.as_before(before, kept) if kept is not None else before
    files = {
        name: (workspace / name, (workspace / name).read_text(encoding="utf-8"), text)
        for name, text in undo.kept_files(root).items()
    }
    if after == before and all(now == text for _path, now, text in files.values()):
        return None
    undo.keep(root, before, {name: now for name, (_p, now, _t) in files.items()})
    for path, _now, text in files.values():
        _replace(path, text.encode("utf-8"))
    if after != before:
        _replace(section, after.encode("utf-8"))
    claims = {}
    if store is not None:
        with claims_of_project(root, store):
            claims = get_paper_claims().load(workspace)
    texts = [
        text_of.as_read(_without_comments(block), claims)
        for block in text_of.blocks(after).values()
    ]
    return {
        "texts": texts,
        "file": section.relative_to(root).as_posix(),
        "front": sorted(files),
    }


def set_front(root: Path, front: Front) -> list[str]:
    """Write title and authors; the parts whose file has a form of its own."""
    workspace = workspace_of(root)
    wanted = []
    if front.title:
        wanted.append((front_matter.TITLE, lambda t: with_title(t, front.title)))
    if front.authors:
        people = (front.authors, front.email)
        wanted.append((front_matter.AUTHORS, lambda t: with_authors(t, *people)))
    before, after, refused = {}, {}, []
    for name, change in wanted:
        text = (workspace / name).read_text(encoding="utf-8")
        new = change(text)
        if new is None:
            refused.append(name)
        elif new != text:
            before[name], after[name] = text, new
    if after:
        section = (workspace / SECTION).read_text(encoding="utf-8")
        undo.keep(root, section, before)
        for name, text in after.items():
            _replace(workspace / name, text.encode("utf-8"))
    return refused


def _without_comments(block: str) -> str:
    lines = [line for line in block.splitlines() if not line.startswith("%")]
    return "\n".join(lines).strip()


def _change(root: Path, section: Path, before: str, after: str) -> None:
    """Write *after*; the paragraphs of *before* can be brought back."""
    if after == before:
        return
    undo.keep(root, before)
    _replace(section, after.encode("utf-8"))


# EOF
