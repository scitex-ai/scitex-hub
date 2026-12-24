"""Everyday words, Japanese and English, and the words tools are described by.

A person says 「棒グラフ」, "graph" or "draw"; the tool says "bar chart",
"figure" or "plot". :func:`asked` turns a request into the words of the tools,
in groups: one group for each thing said, holding every word it may stand for.
A word as it was said counts 1, a word it only means less.

Only everyday words belong here, each with its general meaning. A sentence, or a
word that is only there to bring one request to one tool, does not:
``tests/apps/hub_api/test_find_tools.py`` measures the search with requests that
were written before this list.
"""

from __future__ import annotations

import re
import unicodedata

#: What a word of the lists below counts, beside 1 for the person's own word.
MEANT = 0.7

_WORD = re.compile(r"[a-z0-9]+")
#: "results.csv" names a file and "clean.py" a script, whatever they are called.
_FILE = re.compile(
    r"[\w-]+\.(csv|tsv|xlsx?|txt|md|tex|bib|pyx?|ipynb|json|ya?ml|pdf|png|svg)\b", re.I
)
_CODE = frozenset({"py", "pyx", "ipynb"})
_ENDINGS = (
    ("ies", "y"),
    ("sses", "ss"),
    ("ches", "ch"),
    ("shes", "sh"),
    ("xes", "x"),
    ("ing", ""),
    ("ied", "y"),
    ("ed", ""),
    ("s", ""),
)

#: Words that do not tell one tool from another.
STOP = frozenset(
    """a an the of to in on for and or is it its me my i we us our with from by as at
    be been am are was were this that these those please can could would should you
    your do does did done have has had will not no so if then than there here what
    which who how when into onto out up about any all some just also only very more
    most one now want need like let get got use used using user users ask asks tool
    tools scitex so much many t s m re ve ll d don isn haven hasn didn show give tell
    help make made e g""".split()
)

#: English words and what else they mean.
ENGLISH = {
    "anova": "test statistic difference group",
    "arrange": "compose panel",
    "article": "paper citation",
    "average": "mean descriptive statistic",
    "bibliography": "citation bibtex",
    "bill": "credit usage price",
    "billing": "credit usage price",
    "bonferroni": "multiple comparison correct",
    "budget": "spend cap credit",
    "calculate": "run statistic",
    "calculation": "run compute",
    "cancel": "stop",
    "cap": "spend limit",
    "change": "update edit verify",
    "charge": "credit entry ledger usage",
    "chart": "figure plot",
    "check": "validate verify",
    "cite": "citation reference",
    "code": "script run",
    "collaborator": "share user",
    "colleague": "share user",
    "column": "table data",
    "combine": "compose merge",
    "comment": "review reply",
    "compare": "test difference group",
    "correlation": "scatter test statistic",
    "cost": "credit usage price spent",
    "country": "place",
    "csv": "table file data",
    "data": "file table dataset",
    "dataset": "data source",
    "delete": "remove",
    "deviation": "descriptive statistic error",
    "difference": "test compare group statistic",
    "directory": "folder file list",
    "doi": "citation bibtex paper",
    "download": "download_url export zip",
    "draft": "text file paper",
    "draw": "figure plot",
    "edit": "update file",
    "eeg": "dataset data",
    "erase": "delete",
    "error": "log output",
    "evidence": "claim source",
    "excel": "table file",
    "execute": "run job script",
    "expensive": "price credit",
    "experiment": "run data",
    "fdr": "multiple comparison correct",
    "fee": "price credit usage",
    "figure": "plot",
    "find": "search",
    "finish": "status progress job",
    "fix": "update edit",
    "folder": "directory file list",
    "font": "figure style plot",
    "graph": "figure plot chart",
    "grayscale": "color figure",
    "group": "test compare",
    "hoc": "multiple comparison correct test",
    "holm": "multiple comparison correct",
    "image": "figure",
    "introduction": "text paper",
    "invoice": "credit usage",
    "journal": "citation",
    "key": "token",
    "legend": "figure plot",
    "literature": "citation paper search scholarly",
    "look": "search",
    "luck": "significant test",
    "manuscript": "paper",
    "mean": "average descriptive statistic",
    "median": "descriptive statistic",
    "missing": "descriptive statistic value",
    "money": "credit usage price",
    "month": "usage",
    "number": "claim value",
    "open": "file content",
    "origin": "claim source",
    "outlier": "descriptive statistic value",
    "paired": "test statistic compare",
    "panel": "compose figure",
    "paragraph": "text file paper",
    "participant": "sample",
    "password": "generate",
    "pay": "credit price plan",
    "payment": "credit price plan",
    "pdf": "compile paper",
    "photo": "image",
    "picture": "figure",
    "plan": "price credit",
    "plot": "figure",
    "power": "sample size",
    "price": "credit plan",
    "public": "open",
    "publish": "submission open review",
    "published": "citation search",
    "python": "script code run",
    "quota": "usage limit credit",
    "reader": "review comment",
    "recover": "restore back",
    "redraw": "figure plot reproduce",
    "reference": "citation bibtex",
    "regression": "test statistic correlation",
    "relation": "correlation scatter",
    "relationship": "correlation scatter test",
    "remaining": "balance usage credit",
    "remove": "delete",
    "rename": "move name",
    "repository": "project",
    "reproduce": "verify validate run",
    "restore": "back undo",
    "result": "claim statistic",
    "review": "comment ticket",
    "reviewer": "review comment ticket",
    "rewrite": "update text file",
    "row": "table data",
    "run": "job script",
    "running": "job status",
    "sample": "group",
    "save": "write create file",
    "script": "code run",
    "search": "find list",
    "shorten": "update text file",
    "significant": "test statistic value",
    "source": "origin claim",
    "space": "project folder usage",
    "spend": "credit usage",
    "spent": "credit usage",
    "spreadsheet": "table excel file",
    "statistic": "test",
    "stop": "cancel",
    "storage": "usage file size",
    "student": "academic plan",
    "study": "citation paper project",
    "subject": "sample",
    "subscription": "plan price",
    "summarise": "summary descriptive content",
    "summarize": "summary descriptive content",
    "summary": "descriptive content",
    "survey": "table data",
    "table": "data csv",
    "text": "file content",
    "together": "compose merge",
    "trace": "claim source origin",
    "trust": "verify claim",
    "undo": "restore",
    "upload": "file create",
    "url": "web page",
    "usage": "credit spent",
    "verify": "claim validate check",
    "web": "page internet search",
    "website": "web page",
    "wilcoxon": "test statistic",
    "workspace": "project",
    "write": "create file",
    "xlsx": "table excel file",
    "zip": "export download",
}

#: Japanese words (matched anywhere, the longest first) and what they mean.
JAPANESE = {
    # things
    "プロジェクト": "project",
    "研究": "project citation",
    "フォルダ": "directory folder file list",
    "ディレクトリ": "directory file list",
    "ファイル": "file",
    "データセット": "dataset data source",
    "公開データ": "public dataset source open",
    "オープンデータ": "public dataset source open",
    "データ": "data file table",
    "表": "table csv data",
    "エクセル": "excel table file",
    "列": "column table",
    "行": "row table",
    "論文": "paper citation",
    "原稿": "paper manuscript",
    "本文": "paper manuscript text",
    "文献": "citation literature reference",
    "先行研究": "literature paper search citation scholarly",
    "参考文献": "citation reference bibtex",
    "引用": "citation reference",
    "参照": "reference",
    "書誌": "bibtex citation",
    "著者": "author",
    "抄録": "abstract",
    "要旨": "abstract",
    "雑誌": "journal",
    "数字": "number claim value",
    "数値": "number claim value",
    "値": "value number",
    "主張": "claim",
    "根拠": "claim source evidence",
    "出典": "source claim citation",
    "出どころ": "source claim",
    "由来": "source claim",
    "証拠": "evidence claim",
    "結果": "result claim statistic",
    "解析": "run script analysis",
    "分析": "run script analysis",
    "実験": "experiment data run",
    "再現": "reproduce verify validate run",
    "スクリプト": "script code run",
    "コード": "code script run",
    "プログラム": "code script run",
    "計算": "run compute statistic",
    "ジョブ": "job run",
    "ログ": "log output tail",
    "図": "figure plot",
    "グラフ": "figure plot chart graph",
    "チャート": "figure chart plot",
    "画像": "image figure",
    "棒グラフ": "bar chart figure plot",
    "折れ線": "line plot figure",
    "散布図": "scatter plot figure correlation",
    "箱ひげ": "box whisker plot figure distribution",
    "円グラフ": "pie chart figure plot",
    "ヒストグラム": "histogram distribution figure plot",
    "ヒートマップ": "heatmap matrix figure plot",
    "等高線": "contour figure plot",
    "バイオリン": "violin plot figure distribution",
    "模式図": "diagram figure",
    "流れ図": "diagram flowchart figure",
    "フローチャート": "diagram flowchart figure",
    "誤差": "error bar deviation",
    "エラーバー": "error bar",
    "標準偏差": "standard deviation descriptive statistic",
    "色": "color",
    "凡例": "legend figure",
    "パネル": "panel figure",
    "統計": "statistic test",
    "検定": "test statistic run",
    "有意": "significant test statistic value",
    "差": "difference compare test",
    "群": "group test",
    "グループ": "group test",
    "平均": "mean average descriptive statistic",
    "中央値": "median descriptive statistic",
    "分布": "distribution descriptive histogram",
    "相関": "correlation scatter test statistic",
    "関係": "relation correlation scatter",
    "回帰": "regression",
    "効果量": "effect size",
    "信頼区間": "confidence interval",
    "多重比較": "multiple comparison correct value",
    "人数": "sample size number",
    "例数": "sample size number",
    "サンプル": "sample",
    "サンプルサイズ": "sample size power",
    "検出力": "power sample size",
    "欠損": "missing value",
    "参加者": "participant sample",
    "被験者": "participant subject sample",
    "患者": "patient sample",
    "コメント": "comment review",
    "指摘": "comment review ticket",
    "査読": "review reviewer ticket",
    "レビュー": "review ticket comment",
    "返事": "reply",
    "返信": "reply",
    "料金": "price credit usage plan",
    "お金": "credit usage price",
    "値段": "price",
    "費用": "credit usage price",
    "残高": "credit balance",
    "クレジット": "credit",
    "支払": "credit price",
    "プラン": "plan price credit",
    "上限": "cap limit spend",
    "使用量": "usage credit",
    "今月": "month usage",
    "先月": "month usage",
    "学割": "academic plan eligible",
    "大学": "academic",
    "アカウント": "account user",
    "ユーザー": "user account",
    "鍵": "token key",
    "キー": "token key",
    "トークン": "token key",
    "パスワード": "password",
    "通知": "notification push event",
    "お知らせ": "notification event",
    "設定": "setting",
    "ページ": "page",
    "サイト": "web page site",
    "ウェブ": "web page internet",
    "インターネット": "web internet search",
    "ネット": "web internet search",
    "記事": "web page",
    "アドレス": "url address",
    "リンク": "url link",
    "メモ": "note file",
    "名前": "name",
    "中身": "content file text",
    "内容": "content text",
    "一覧": "list",
    "全部": "list",
    "容量": "size usage",
    "版": "version",
    "バージョン": "version",
    "動かし": "run execute script",
    "走っ": "run job",
    "流し": "run job script",
    "エラー": "error log output",
    "終わ": "finish status job",
    "なおし": "update edit",
    "ばらつき": "deviation error bar descriptive",
    "点々": "scatter plot figure",
    "棒": "bar chart figure",
    "点": "point",
    "重複": "duplicate merge",
    "文字": "font text",
    "チェック": "check validate verify",
    "ずれ": "check validate verify difference",
    "合って": "check validate verify",
    "場所": "place project folder",
    "段落": "paragraph text file",
    "短く": "shorten text",
    "安い": "price plan",
    "学生": "academic plan",
    "使え": "usage",
    "残り": "balance remaining usage",
    "どこから": "source origin claim",
    "外れ値": "outlier descriptive statistic value",
    "分散分析": "anova test statistic",
    "t検定": "test statistic difference",
    "前後": "paired test compare",
    # what is to be done
    "探": "search find list",
    "検索": "search find list",
    "調べ": "search find look",
    "入って": "content list",
    "見せ": "open read list",
    "見たい": "open read list",
    "見つけ": "find search",
    "開い": "open read content",
    "開け": "open read content",
    "開く": "open read content",
    "読": "read content",
    "教え": "read",
    "作": "create",
    "新し": "new create",
    "書": "write",
    "描": "draw figure plot",
    "保存": "save write create",
    "入れ": "add create",
    "追加": "add create",
    "登録": "register create",
    "直し": "update edit",
    "直す": "update edit",
    "変え": "update change",
    "変更": "update change",
    "更新": "update",
    "編集": "edit update",
    "消": "delete remove",
    "削除": "delete remove",
    "捨て": "delete remove",
    "移": "move",
    "動か": "move run",
    "名前を変": "rename move name",
    "名前変更": "rename move name",
    "改名": "rename name",
    "コピー": "copy",
    "複製": "copy",
    "戻": "restore reset back",
    "元に戻": "restore reset back",
    "やり直": "reset start over",
    "最初から": "reset start over",
    "止め": "cancel stop",
    "中止": "cancel stop",
    "解約": "cancel plan",
    "取り消": "cancel withdraw",
    "実行": "run execute",
    "走らせ": "run execute script",
    "確認": "check validate verify",
    "確かめ": "check validate verify",
    "検証": "verify validate claim check",
    "正し": "correct verify validate",
    "比べ": "compare test difference group",
    "比較": "compare test difference group",
    "まとめ": "summary",
    "集計": "descriptive statistic summary count",
    "アップロード": "upload file",
    "ダウンロード": "download export zip",
    "圧縮": "zip export",
    "取り込": "import fetch add",
    "取得": "get fetch",
    "公開": "public publish open submission",
    "共有": "share collaborator",
    "投稿": "submission",
    "コンパイル": "compile",
    "組版": "compile latex",
    "送": "send",
    "続き": "continue",
    "進み": "progress status",
    "進捗": "progress status",
    "状態": "status state",
}
_JA = sorted(JAPANESE, key=len, reverse=True)


def stem(word: str) -> str:
    """*word* without its ending: ``projects`` and ``project`` are one word."""
    for ending, instead in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            if ending == "s" and word.endswith(("ss", "us", "is")):
                return word
            cut = word[: len(word) - len(ending)] + instead
            if ending in ("ing", "ed") and len(cut) > 3 and cut[-1] == cut[-2]:
                cut = cut[:-1]  # plotting: plot
            return cut.removesuffix("e") if len(cut) > 4 else cut
    return word.removesuffix("e") if len(word) > 4 else word


_STOP = STOP | {stem(word) for word in STOP}
_MEANINGS = {
    stem(word): {stem(m) for m in meant.replace("_", " ").split()}
    for word, meant in ENGLISH.items()
}


def words(text: str) -> list[str]:
    """The words of an English text, without the ones that say nothing."""
    plain = unicodedata.normalize("NFKC", text or "").lower().replace("'", " ")
    found = (stem(word) for word in _WORD.findall(plain))
    return [word for word in found if word not in _STOP and len(word) > 1]


#: Words for what is done, not for what it is done to.
_DOING = frozenset(
    stem(word)
    for word in """add change check copy create delete edit find get list look make
    move new open read remove run save search see start stop update write""".split()
)


def names_a_thing(group: dict[str, float]) -> bool:
    """Whether *group* is about a thing: 「文献」, unlike 「探す」."""
    return max(group, key=group.get) not in _DOING


def _group(said: list[tuple[str, float]]) -> dict[str, float]:
    group: dict[str, float] = {}
    for word, weight in said:
        if word not in _STOP:
            group[word] = max(group.get(word, 0), weight)
    return group


def asked(text: str) -> list[dict[str, float]]:
    """The things a request is about: for each, its words and their weights."""
    left = unicodedata.normalize("NFKC", text or "")
    groups = []
    names = [ending.lower() for ending in _FILE.findall(left)]
    left = _FILE.sub(" ", left)
    if any(ending in _CODE for ending in names):
        groups.append(_group([("script", 1), ("run", MEANT)]))
    elif names:
        groups.append(_group([("file", 1), ("content", MEANT)]))
    for word in dict.fromkeys(words(left)):
        meant = [(m, MEANT) for m in _MEANINGS.get(word, ())]
        groups.append(_group([(word, 1), *meant]))
    for said in _JA:
        if said not in left:
            continue
        left = left.replace(said, " ")
        # The first word is the translation, the others what goes with it.
        meant = [stem(m) for m in JAPANESE[said].split()]
        groups.append(_group([(m, MEANT if n else 1) for n, m in enumerate(meant)]))
    return [group for group in groups if group]


# EOF
