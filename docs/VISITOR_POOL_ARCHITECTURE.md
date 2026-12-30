# Visitors without an account

**The visitor pool is retired.** The Hub no longer creates or lends visitor
accounts, and `tests/develop/test_visitor_retirement_contract.py` keeps them out
of the deployment. This page explains the former design, because migrations and
old release notes still name it.

## The design

- A small, fixed number of accounts was prepared in advance, each with a project
  of its own.
- Somebody without an account who opened an app was lent one of them for a
  limited time. A random token in the visitor's own session named the loan.
- Each loan used another account, so the ordinary rules between accounts kept
  the visitors apart: the owner of a project, the folder of a user, and the
  filter on every database query. These accounts had no password.
- When the time was over, the account became free for the next visitor. A visitor
  who signed up before that took the project along.

## Why it was replaced

Prepared accounts are accounts: they need an owner, cleaning and limits like any
other, for people who only want to look. Public pages and example projects can
be read without an account now, and working on something of one's own starts with
signing up.
