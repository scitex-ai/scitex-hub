"""Built-in error aggregation: capture, group, scrub, notify, retain.

Design note: GITIGNORED/design/hub-error-aggregation-20261204.md (card
``hub-error-aggregation-20261204``). Replaces the one-mail-per-error
``mail_admins`` rail with a staff-only grouped view, mail on a NEW fingerprint
or a regression, and a daily digest.
"""
