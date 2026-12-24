"""An English word for a name in a table, for a paper set without Japanese fonts.

In this order: what the person himself wrote (「統制は control」), what the model
says, and the common words of experiments below. A name nobody can translate
gets none; the caller then counts the groups.
"""

from __future__ import annotations

import re

#: Words of group and measure columns that mean one thing.
COMMON = {
    "統制": "control",
    "統制群": "control",
    "対照": "control",
    "対照群": "control",
    "コントロール": "control",
    "実験": "experimental",
    "実験群": "experimental",
    "介入": "intervention",
    "介入群": "intervention",
    "処置": "treatment",
    "処置群": "treatment",
    "偽薬": "placebo",
    "プラセボ": "placebo",
    "実薬": "active drug",
    "薬": "drug",
    "健常": "healthy",
    "健常者": "healthy",
    "患者": "patient",
    "男性": "male",
    "男": "male",
    "女性": "female",
    "女": "female",
    "事前": "before",
    "前": "before",
    "事後": "after",
    "後": "after",
    "睡眠不足": "sleep-deprived",
    "断眠": "sleep-deprived",
    "通常睡眠": "normal sleep",
    "高齢": "older",
    "高齢者": "older",
    "若年": "younger",
    "若年者": "younger",
    "反応時間": "reaction time",
    "正答率": "accuracy",
    "得点": "score",
    "点数": "score",
    "スコア": "score",
    "体重": "body weight",
    "身長": "height",
    "血圧": "blood pressure",
    "心拍数": "heart rate",
    "体温": "body temperature",
    "年齢": "age",
    "濃度": "concentration",
    "温度": "temperature",
    "時間": "time",
    "測定値": "measured value",
    "値": "value",
}


def _from_message(name: str, message: str) -> str:
    """``control`` of 「統制は control」, 「統制 = control」 or 「統制（control）」."""
    pattern = (
        re.escape(name)
        + r"\s*(?:は|を|=|＝|:|：|→|\(|（)\s*[「\"“]?([A-Za-z][A-Za-z '-]{0,59})"
    )
    found = re.search(pattern, message or "")
    return " ".join(found[1].split()) if found else ""


def word_for(name: str, model: str = "", message: str = "") -> str:
    """The English word for *name*, or ""."""
    return _from_message(name, message) or model.strip() or COMMON.get(name.strip(), "")


# EOF
