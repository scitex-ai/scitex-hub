"""Prepaid credits: an append-only, hash-chained ledger per account and per key.

Operator direction 2026-11-29: a Free plan plus prepaid credits, no
subscriptions. Modules, one job each:

* :mod:`.config`    — typed view of ``settings.CREDITS`` (placeholders) and the catalog.
* :mod:`.ledger`    — the only writer: grant, purchase, debit, balance, history.
* :mod:`.grants`    — the monthly free grant (email-verified accounts only).
* :mod:`.rates`     — prices a metered event from the catalog rate card.
* :mod:`.promotion` — the SciTeX promotion account: sponsored usage and its budget.
* :mod:`.gate`      — refuse a call BEFORE it runs when the payer has no credit.
* :mod:`.meter`     — ``ApiUsageMeter``, the SDK ``SCITEX_API_METER`` host hook.

Contract with the SDK metering/admission hooks (W4, public light compute):
``gate.require_credit``, ``ledger.has_paid_credit``,
``promotion.promotion_spend_usd``, ``promotion.promotion_budget_usd`` and
``promotion.promotion_budget_exhausted``. The SDK is never imported here.
"""
