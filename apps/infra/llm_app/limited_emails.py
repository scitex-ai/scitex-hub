"""An account's AI limit survives deleting the account and signing up again.

The rule (``AssistantAccountRule``) goes with the account. So that deleting it
is not a way out, the addresses of a limited account are kept as keyed hashes,
for the same period as the turn records, and a new account with one of them is
limited from its creation. Another address is another person to the Hub: this
does not, and cannot, recognise somebody who signs up with a different one.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db.models.signals import post_save, pre_delete
from django.utils.crypto import salted_hmac


def _hashed(email: str) -> str:
    address = (email or "").strip().lower()
    if not address:
        return ""
    return salted_hmac("llm_app.limited_email", address, algorithm="sha256").hexdigest()


def _addresses(user) -> set[str]:
    from allauth.account.models import EmailAddress

    known = EmailAddress.objects.filter(user=user).values_list("email", flat=True)
    return {h for h in map(_hashed, [user.email, *known]) if h}


def remember_limit(sender, instance, **_kwargs) -> None:
    """Before an account is deleted: keep its limit, if it has one."""
    from .assistant.approval import only_approved_id
    from .models import AssistantLimitedEmail

    if only_approved_id(instance.pk):
        AssistantLimitedEmail.objects.bulk_create(
            [AssistantLimitedEmail(email_hash=h) for h in _addresses(instance)],
            ignore_conflicts=True,
        )


def _limit(user, email: str) -> None:
    from .models import AssistantAccountRule, AssistantLimitedEmail

    hashed = _hashed(email)
    kept = AssistantLimitedEmail.objects.filter(email_hash=hashed)
    if hashed and kept.exists():
        AssistantAccountRule.objects.update_or_create(
            user=user,
            defaults={
                "only_approved_destinations": True,
                "updated_by_username": "(deleted account)",
            },
        )
        # The account carries it now; deleting the account keeps it again.
        kept.delete()


def limit_again(sender, instance, created, update_fields=None, raw=False, **_kwargs):
    """A new account, or a new address of one, that was limited before."""
    if not raw and (created or update_fields is None or "email" in update_fields):
        _limit(instance, instance.email)


def limit_address(sender, instance, raw=False, **_kwargs) -> None:
    if not raw:
        _limit(instance.user, instance.email)


def connect() -> None:
    from allauth.account.models import EmailAddress

    uid, user_model = "llm_app.limited_emails", get_user_model()
    pre_delete.connect(remember_limit, sender=user_model, dispatch_uid=uid)
    post_save.connect(limit_again, sender=user_model, dispatch_uid=uid)
    post_save.connect(limit_address, sender=EmailAddress, dispatch_uid=uid)


# EOF
