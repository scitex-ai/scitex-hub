"""Whole steps for an AI with a small limit: a first piece of research works.

A new person gets a free model with about 8,000 tokens a minute. Measured on
2026-12-24 with a doctoral student who does not program: comparing two groups
failed five times out of five, a number was "confirmed" that no tool had read,
and "PDF · done" stood over no PDF. So for such a model

* the message itself says what is wanted (:mod:`.request`), and only the tools
  for it are offered (:mod:`.setup`);
* a tool is a whole step, calculated by the server with SciTeX's packages in a
  recorded run (:mod:`.tools`, :mod:`.recorded_run`, :mod:`.paper`,
  :mod:`.origin`);
* the answer is written from the step's result (:mod:`.words`), and a clear order
  asks no AI at all (:mod:`.unfinished`), so it works while the service is busy and
  with the free messages, which have no tools (``views/chat_funded.py``).

``payload/compare_groups.py`` and :mod:`.results_paragraph` know nothing of the
Hub; they are meant to move into scitex-stats and scitex-writer.
"""
