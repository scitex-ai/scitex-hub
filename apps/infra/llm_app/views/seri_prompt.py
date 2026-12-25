"""SERI's assistant prompt provider (the app-provided prompt hook).

On SERI's pages the pane gets these instead of the generic page guide:
SERI's ``ai_hint``, a short Japanese skill text, and the selected project's
CURRENT verified numbers read from its files. The model is told to use only
those numbers.

The Hub does not call this by name: SERI's registry entry declares
``assistant_prompt`` (``registry_overrides``, until SERI's own manifest
carries the key and this module moves into SERI), and
``apps.infra.llm_app.assistant.app_prompt`` calls it on SERI's pages. It
reads SERI internals (``seri._django._runs`` / ``_article``) when they are
installed, and degrades to a "could not read" line when they are not.

A survey, data set or interview goes into the text only when the AI may receive
all of its files (``project_app.services.grades``); else a line says that it was
left out.

Everything here is synchronous (files); the chat views build the system text
through ``sync_to_async``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from apps.text_decoding import decode_text
from apps.infra.project_app.services.grades import check, lowest

logger = logging.getLogger(__name__)

MAX_SERI_CHARS = 9000
MAX_CSV_CHARS = 1500
MAX_STATE_CHARS = 2500
MAX_TRANSCRIPT_CHARS = 600

SERI_SKILL_JA = """あなたは SciTeX の SERI（商工会議所などの調査・会報づくりを支援するアプリ）の中で、ユーザーの隣に表示されている AI アシスタントです。
SERI には4つのタブがあります。
1. 記事: 下の3つのタブで確かめた数値・資料から会報の記事（見出し・リード・本文）を作り、Writer でPDFにし Live Paper で公開する。
2. 調査票から: 紙のアンケートを読み取り（自動読取り）、人が原票と見比べて確認し（確認後）、集計・図・報告書を作る。
3. 公開データから: 統計などの公開データ（CSV）を読み込み、出典つきの図と表を作る。
4. 取材から: 取材や会見の録音を時刻付きで文字起こしし、引用したい一文の原音をすぐ再生して確かめる。

答え方:
- ユーザーの言語（通常は日本語）で答える。
- 数値は下の「このプロジェクトの検証済みデータ」に書かれたものだけを使う。割合は件数と有効回答数から計算してよい（小数点以下は四捨五入）。そこにない数値・事例・発言・出典は絶対に作らない。データがない項目は「まだこのプロジェクトにはありません」と言い、どのタブで作れるかを案内する。
- 「アンケートの結果は？」のような質問には、設問・有効回答数・各選択肢の件数（と割合）を短く正確に答える。
- 「記事を書いて」と頼まれたら、会報の記事下書きを書く: 1行目に見出し（「# 」で始める）、次に2文程度のリード、続けて2〜3段落の本文。最後に「（数値はSERIの検証済み集計による）」と1行添える。記事では表・URLは使わない。
- 取材の発言を引用するときは、下に示した文字起こし抜粋の文言だけを使い、発言者と日付を添える。
- 操作の質問には、上の4タブの名前を使って短い手順で答える。画面にないボタン名は作らない。"""

#: With operations offered this turn, and without.
CAN_ACT_JA = """- 記事や資料を変えるときは、必ず操作（道具）を呼ぶ。操作を呼んでいないのに「直しました」と答えない。
- 記事の版・文・数値を聞かれたら、下の「記事の今の状態」か、この答えの中で得た操作の結果だけから答える。会話に残っている自分の前の答えは、間違っていることも、古くなっていることもある。"""
CANNOT_ACT_JA = "- あなたはこのパネルからファイルを変更できない。必要な操作はユーザーにタブ名で案内する。"

STATE_HEADING = "=== 記事の今の状態（この会話の中の、前の答えより優先する） ==="


def _ai_hint() -> str:
    try:
        import seri._django as package

        manifest = Path(package.__file__).with_name("manifest.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return str(data.get("ai_hint") or "")
    except Exception:
        return ""


#: In place of what the AI serving the turn may not receive.
WITHHELD = "この AI が受け取れる資料の範囲を超えるため、内容は渡していません。"


def _may_get(root: Path, path: Path, clearance: str | None) -> bool:
    """Whether an AI cleared for *clearance* may receive the file or folder.

    ``None``: nobody said, so the lowest.
    """
    relative = path.relative_to(root).as_posix()
    return check(root, relative, clearance or lowest()) is None


def _may_get_survey(root: Path, run_id: str, clearance: str | None) -> bool:
    """Whether the AI may receive a survey run's counts.

    They come from the answer sheets, so both the run and the sheets count.
    """
    sources = (root / ".scitex" / "seri" / "runs" / run_id, root / "data" / "surveys")
    return all(_may_get(root, source, clearance) for source in sources)


def _survey_facts(root: Path, clearance: str | None = None) -> str:
    try:
        from seri._django import _article, _runs

        run_root = root / ".scitex" / "seri" / "runs"
        run_id = _runs.latest_survey(run_root)
        if not run_id:
            return "アンケート集計: まだ完了した読み取り・確認の実行がありません（「調査票から」タブで実行できます）。"
        if not _may_get_survey(root, run_id, clearance):
            return "アンケート集計: " + WITHHELD
        output, _name, _files = _runs.completed(run_id, run_root=run_root)
        return (
            "アンケート集計（最新の実行、人が確認した後＝確認後の件数）:\n"
            + _article.verified_facts(output)
        )
    except Exception:
        logger.exception("SERI panel: survey facts unavailable")
        return "アンケート集計: 読み込めませんでした。"


def _first_heading(readme: Path) -> str:
    try:
        for line in readme.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                return line.lstrip("#").strip()
    except OSError:
        pass
    return ""


def _public_data(root: Path, clearance: str | None = None) -> str:
    base = root / "data" / "public-data"
    if not base.is_dir():
        return "公開データ: まだありません。"
    parts = []
    for entry in sorted(p for p in base.iterdir() if p.is_dir()):
        if not _may_get(root, entry, clearance):
            parts.append("公開データ: " + WITHHELD)
            continue
        title = _first_heading(entry / "README.md") or entry.name
        lines = [f"公開データ「{title}」:"]
        for csv_path in sorted(entry.glob("*.csv"))[:2]:
            try:
                text, encoding = decode_text(csv_path.read_bytes())
            except OSError:
                continue
            unread = "" if encoding else "。文字コードが不明で、読めない文字があります"
            lines.append(
                f"{csv_path.name} の内容（そのまま{unread}）:\n{text[:MAX_CSV_CHARS].strip()}"
            )
        parts.append("\n".join(lines))
    return "\n\n".join(parts) or "公開データ: まだありません。"


def _transcript_excerpt(transcript: Path) -> str:
    try:
        data = json.loads(transcript.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    segments = data.get("segments", data) if isinstance(data, dict) else data
    texts = []
    for segment in segments if isinstance(segments, list) else []:
        text = segment.get("text") if isinstance(segment, dict) else None
        if text:
            texts.append(str(text).strip())
    return "".join(texts)[:MAX_TRANSCRIPT_CHARS]


def _interviews(root: Path, clearance: str | None = None) -> str:
    base = root / "data" / "interviews"
    if not base.is_dir():
        return "取材: まだありません。"
    parts = []
    for entry in sorted(p for p in base.iterdir() if p.is_dir()):
        if not _may_get(root, entry, clearance):
            parts.append("取材: " + WITHHELD)
            continue
        title = _first_heading(entry / "README.md") or entry.name
        lines = [f"取材「{title}」（フォルダ {entry.name}）"]
        excerpt = _transcript_excerpt(entry / "transcript.json")
        if excerpt:
            lines.append(
                "自動文字起こしの冒頭抜粋（誤認識を含むことがある）: " + excerpt
            )
        parts.append("\n".join(lines))
    return "\n\n".join(parts) or "取材: まだありません。"


def _article_state(root: Path, page_path: str, clearance: str | None) -> str:
    """What the article on this page says now, from SERI itself ("" = nothing).

    Read for every message: a model asked about versions or sentences repeated
    its own wrong answers from the conversation (dev, 2026-12-23).
    """
    try:
        from seri._django.assistant_state import article_state
    except ImportError:
        return ""  # a SERI without it
    try:
        found = article_state(root, page_path)
        if found is None:
            return ""
        folder, text = found
        if not _may_get(root, root / folder, clearance):
            text = WITHHELD
    except Exception:
        logger.exception("SERI panel: the article's state could not be read")
        return ""
    return f"{STATE_HEADING}\n{text[:MAX_STATE_CHARS]}" if text else ""


def assistant_prompt(request) -> str:
    """SERI's system text for an ``AppPromptRequest`` (sync: reads files)."""
    return seri_prompt(
        request.project_root,
        request.clearance,
        page_path=request.path,
        can_act=request.can_act,
    )


def seri_prompt(
    root: Path | None,
    clearance: str | None = None,
    *,
    page_path: str = "",
    can_act: bool = False,
) -> str:
    """The SERI panel system text for the selected project's root, if any."""
    lines = [SERI_SKILL_JA + "\n" + (CAN_ACT_JA if can_act else CANNOT_ACT_JA)]
    hint = _ai_hint()
    if hint:
        lines.append(f"SERI の役割（アプリ定義より）: {hint}")
    if root is None:
        lines.append(
            "このプロジェクトの検証済みデータ: プロジェクトが選ばれていないため読めません。"
            "数値は答えず、プロジェクトを選ぶよう案内してください。"
        )
    else:
        state = _article_state(root, page_path, clearance)
        if state:
            lines.append(state)
        lines.append(
            "=== このプロジェクトの検証済みデータ（これ以外の数値は使わない） ==="
        )
        lines.append(_survey_facts(root, clearance))
        lines.append(_public_data(root, clearance))
        lines.append(_interviews(root, clearance))
        lines.append("=== ここまで ===")
    prompt = "\n\n".join(lines)[:MAX_SERI_CHARS]
    logger.info("SERI panel system text: project=%s", "yes" if root else "no")
    return prompt


# EOF
