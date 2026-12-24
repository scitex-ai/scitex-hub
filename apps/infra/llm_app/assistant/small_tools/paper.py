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


def _add_figure(root: Path, workspace: Path, slug: str, result: dict, words) -> str:
    """Put the comparison's figure into the paper; its LaTeX label ("" = none)."""
    image = root / "figures" / f"{slug}.png"
    if not image.is_file() or not image.resolve().is_relative_to(root.resolve()):
        return ""
    folder = workspace / FIGURES
    folder.mkdir(parents=True, exist_ok=True)
    name = _figure_name(folder, slug)
    _replace(folder / f"{name}.png", image.read_bytes())
    measure = text_of.escaped(words.get(result.get("value") or "", "") or "values")
    groups = text_of.escaped(", ".join(words[g["name"]] for g in result["groups"]))
    caption = (
        f"\\caption{{\\textbf{{{measure[0].upper() + measure[1:]} by group.}}\\\\\n"
        f"\\smallskip\nPoints: single values of each group ({groups}). Box: median "
        "and quartiles. Black: mean with its 95\\% confidence interval.\n}\n"
        f"\\label{{fig:{name}}}\n"
    )
    _replace(folder / f"{name}.tex", caption.encode("utf-8"))
    return f"fig:{name}"


def write_results(root: Path, store, comparison: dict, given_words: dict) -> dict:
    """Write the comparison's paragraph and figure into the paper's Results."""
    from apps.workspace.writer_app.services.compiler import get_paper_claims

    if store is None:
        raise CannotWrite("no_store")
    slug, result = comparison["name"], comparison["result"]
    words = text_of.words_for(result, given_words)
    workspace = workspace_of(root)
    section = workspace / SECTION
    with claims_of_project(root, store):
        paper_claims = get_paper_claims()
        claims = paper_claims.load(workspace)
        # First without the figure: a missing claim must leave no figure behind.
        text_of.paragraph(slug, result, claims, words)
        label = _add_figure(root, workspace, slug, result, words)
        text, used = text_of.paragraph(slug, result, claims, words, label)
        block = text_of.block(slug, text, used)
        after = text_of.with_block(section.read_text(encoding="utf-8"), slug, block)
        _replace(section, after.encode("utf-8"))
        line = after[: after.index(text)].count("\n") + 1
        _say_where(paper_claims, workspace, claims, used, line)
        paper_claims.render(str(workspace))
    return {
        "text": text,
        "words": {k: v for k, v in words.items() if k != v},
        "file": section.relative_to(root).as_posix(),
        "values": [str(claims[c]["value"]["value"]) for c in used],
    }


def write_given(root: Path, sentence: str, message: str) -> dict:
    """Write the person's own sentence, marked as his and not calculated."""
    text = text_of.given_paragraph(sentence, message)
    section = workspace_of(root) / SECTION
    before = section.read_text(encoding="utf-8")
    after = text_of.with_block(before, "given", text_of.block("given", text))
    _replace(section, after.encode("utf-8"))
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
    if after != before:
        _replace(section, after.encode("utf-8"))
    return after != before


# EOF
