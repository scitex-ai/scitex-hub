"""Switch between accounts one person has linked by signing in to both.

Operator, 2026-12-12: a person with two accounts (their own, and a demo
account such as ``seri-demo``) switches between them from the header menu.

The rules, each enforced in :mod:`.service` and pinned by
``tests/security/test_account_switching.py``:

* Linking needs BOTH accounts' passwords (and each one's second factor when
  it has one). Switching works in both directions, so proving only the other
  account would let a stolen session plant a permanent way back in.
* A link is valid only while both passwords are unchanged: it stores each
  account's session-auth hash, the same value Django uses to end sessions on
  a password change.
* Switching rotates the session (and the CSRF token), is POST-only with CSRF,
  and writes one audit row.
* Staff and superuser accounts are never entered without their password,
  link or no link.
"""
