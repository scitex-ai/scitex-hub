"""Results the person sees and the AI does not.

A person's own files are above the lowest grade unless he says otherwise, and a
free outside AI may receive the lowest only. The four steps need no AI to read
them: the server calculates and writes the answer. So such a step runs, its
answer goes to the person alone, and the AI is told only that it was shown.

The conversation comes back from the browser with the next question. An answer
that was kept back carries an invisible sign at its start and its end (a long
answer comes back without its middle); a message with the sign goes to an AI
only when that AI may receive everything.
"""

from __future__ import annotations

SIGN = "​⁠​⁠"
#: What an AI reads in place of such an answer.
NOTE = (
    "(The result of a step was shown to the user here. It holds the user's own "
    "material, which you may not receive.)"
)


def signed(answer: str) -> str:
    return f"{SIGN}{answer}{SIGN}"


def for_history(raw, entry):
    """*raw* as *entry*'s AI may get it (``None``: an AI without a clearance)."""
    from apps.infra.project_app.services.grades import highest, may_receive

    if not isinstance(raw, list):
        return raw
    whole = entry is not None and may_receive(entry.clearance, highest())
    kept = []
    for item in raw:
        text = item.get("text") if isinstance(item, dict) else None
        if isinstance(text, str) and SIGN in text:
            item = {**item, "text": text.replace(SIGN, "") if whole else NOTE}
        kept.append(item)
    return kept


# EOF
