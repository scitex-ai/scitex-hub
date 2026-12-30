"""Official notices from SciTeX to registered users (Terms changes and the like).

A notice is data: an id, a bilingual subject, and a pair of templates (HTML and
plain text) that extend the shared branded layout
``auth_app/emails/notice/base.html`` / ``base.txt``. Adding a future notice is
one :class:`~.registry.Notice` entry plus its two templates; the layout, the
sender (``DEFAULT_FROM_EMAIL``, no-reply@), the Reply-To (the public contact
address), the delivery ledger and the throttled, idempotent broadcast are shared.

* :mod:`.registry` -- the notices and how each is rendered;
* :mod:`.send` -- one review copy (``send_demo``) and the broadcast
  (``broadcast``), both recorded in :class:`.models.UserNoticeDelivery`;
* ``manage.py send_user_notice`` -- the operator's entry point.

This package's ``__init__`` imports nothing, so ``auth_app.models`` can
re-export the ledger table without an import cycle.
"""
