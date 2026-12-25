"""An organisation's own account: the same mechanism as a user's (uid 3401).

Everything that runs and bills a SciTeX Workspace is keyed by a ``User``: the
broker's allocation and its instance (``scitex-<username>``), the compute uid
(``ComputeIdentity``), the ``WorkloadSession`` rows the usage is rated from,
the spend gate (``BillingAccountState``, ``SpendControl``, the plan). An
organisation therefore gets a real ``User``, its service account, named after
its slug, so its Workspace mounts ``data/organizations/<org>`` at
``/home/<org>`` and its plan pays (operator decision 1a, uid 3411), through the
same code as a user's and with nothing handled by hand.

The account is created on first need (:func:`service_account_for`). Nobody
signs in as it: it has no usable password, and no Gitea or Linux account is
provisioned for it (``accounts_app.signals.should_provision_external_accounts``).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.translation import gettext as _


class ServiceAccountUnavailable(Exception):
    """The organisation cannot have its own account; ``str()`` says why."""


def is_service_account(user) -> bool:
    """Whether ``user`` is an organisation's service account."""
    from .models import Organization

    pk = getattr(user, "pk", None)
    return (
        pk is not None and Organization.objects.filter(service_account_id=pk).exists()
    )


def organization_of(user):
    """The organisation whose service account ``user`` is, or ``None``."""
    from .models import Organization

    pk = getattr(user, "pk", None)
    if pk is None:
        return None
    return Organization.objects.filter(service_account_id=pk).first()


def _refuse(org, why: str) -> ServiceAccountUnavailable:
    return ServiceAccountUnavailable(
        _("%(org)s cannot have its own account: %(why)s")
        % {"org": org.slug or org.name, "why": why}
    )


def service_account_for(org):
    """The service account of ``org``, created on first need.

    Its username is the organisation's slug, so the Workspace sees the
    organisation's home at ``/home/<org>``. Raises
    :class:`ServiceAccountUnavailable` when the slug is no valid username on
    the compute nodes, or a person's account already holds that name.
    """
    from apps.workspace.console_app.services.compute_user import (
        validate_posix_username,
    )

    from .models import Organization

    if org.service_account_id is not None:
        return org.service_account
    slug = org.slug or ""
    try:
        validate_posix_username(slug)
    except ValueError:
        raise _refuse(
            org, _("its name %(slug)s is not a valid account name.") % {"slug": slug}
        ) from None
    User = get_user_model()
    with transaction.atomic():
        locked = Organization.objects.select_for_update().get(pk=org.pk)
        if locked.service_account_id is not None:
            org.service_account = locked.service_account
            return org.service_account
        if User.objects.filter(username=slug).exists():
            raise _refuse(
                org,
                _("the name %(slug)s belongs to a person's account.") % {"slug": slug},
            )
        # Created inactive and linked first, then activated: the activation
        # signal provisions external accounts, and it must already see that
        # this is a service account (it provisions none for one).
        account = User(username=slug, is_active=False)
        account.set_unusable_password()
        account.save()
        locked.service_account = account
        locked.save(update_fields=["service_account"])
        account.is_active = True
        account.save(update_fields=["is_active"])
    org.service_account = account
    return account


# EOF
