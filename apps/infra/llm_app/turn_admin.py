"""Django admin of the restricted AI destinations: approvals and turn records.

Django permissions decide who sees what (superusers have all):

* approvals: ``view`` / ``add`` / ``change`` to prepare one,
  ``approve_assistantdestinationapproval`` to approve or revoke, and to
  limit an account to its approved destinations;
* records: ``view_assistantturnrecord`` to read,
  ``export_assistantturnrecord`` to export. Nobody can edit or delete them.

Opening or exporting a record writes a Django admin log entry (``LogEntry``)
naming the reader first; if that fails, the content is not given.
"""

from __future__ import annotations

import json

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from .assistant.record_history import resolved
from .turn_models import (
    AssistantAccountRule,
    AssistantDestinationApproval,
    AssistantTurnRecord,
)
from .turn_retention import unexpired


class ApprovalForm(forms.ModelForm):
    """Picks one of the configured destinations: a limited account needs an
    approval for any of them (``AssistantAccountRule``)."""

    destination_id = forms.ChoiceField(label="Destination")

    class Meta:
        model = AssistantDestinationApproval
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "destination_id" in self.fields:
            self.fields["destination_id"].choices = _destinations().items()


def _destinations() -> dict[str, str]:
    from .assistant.destinations import configured_entries

    return {
        entry.id: f"{entry.label} ({entry.model}, {entry.api_base})"
        + ("" if entry.requires_approval else " - open to ordinary accounts")
        for entry in configured_entries()
    }


@admin.register(AssistantDestinationApproval)
class AssistantDestinationApprovalAdmin(admin.ModelAdmin):
    """One person's use of one closed destination; only the actions decide."""

    form = ApprovalForm
    list_display = [
        "user",
        "destination_label",
        "status",
        *AssistantDestinationApproval.CONFIRMATIONS,
        "expires_at",
        "reviewed_by",
        "reviewed_at",
    ]
    list_filter = ["status", "destination_label"]
    search_fields = ["user__username", "destination_label", "=destination_id"]
    autocomplete_fields = ["user"]
    exclude = ["destination_label", "reviewed_by_username"]
    actions = ["approve", "revoke"]

    def get_readonly_fields(self, request, obj=None):
        fields = ["status", "created_at", "reviewed_by", "reviewed_at"]
        if obj is not None:
            fields += ["user", "destination_id"]
            if obj.status == obj.Status.APPROVED:
                # Changing what was approved needs a revoke and a new approval.
                fields += [*obj.CONFIRMATIONS, "expires_at"]
        return fields

    def save_model(self, request, obj, form, change):
        if not change:
            from .assistant.destinations import configured_entries

            obj.destination_label = next(
                e.label for e in configured_entries() if e.id == obj.destination_id
            )
        super().save_model(request, obj, form, change)

    def has_approve_permission(self, request) -> bool:
        return request.user.has_perm("llm_app.approve_assistantdestinationapproval")

    def _decide(self, request, queryset, name: str) -> None:
        done = 0
        for pk in queryset.values_list("pk", flat=True):
            with transaction.atomic():
                approval = AssistantDestinationApproval.objects.select_for_update().get(
                    pk=pk
                )
                try:
                    getattr(approval, name)(request.user)
                except ValidationError as exc:
                    self.message_user(
                        request, f"{approval}: {exc.messages[0]}", messages.ERROR
                    )
                    continue
                self.log_change(request, approval, f"Set to {approval.status}.")
            done += 1
        if done:
            self.message_user(request, f"{done} approval(s): {name} done.")

    @admin.action(
        description="Approve: all three points are confirmed", permissions=["approve"]
    )
    def approve(self, request, queryset):
        self._decide(request, queryset, "approve")

    @admin.action(
        description="Revoke: refused from the next request on",
        permissions=["approve"],
    )
    def revoke(self, request, queryset):
        self._decide(request, queryset, "revoke")


@admin.register(AssistantAccountRule)
class AssistantAccountRuleAdmin(admin.ModelAdmin):
    """Limits an account to its approved destinations; for whoever may approve."""

    list_display = [
        "user",
        "only_approved_destinations",
        "updated_by_username",
        "updated_at",
    ]
    list_filter = ["only_approved_destinations"]
    search_fields = ["user__username"]
    autocomplete_fields = ["user"]
    readonly_fields = ["updated_by_username", "updated_at"]

    def _may(self, request, obj=None) -> bool:
        return request.user.has_perm("llm_app.approve_assistantdestinationapproval")

    has_view_permission = has_change_permission = has_delete_permission = _may
    has_add_permission = has_module_permission = _may

    def save_model(self, request, obj, form, change):
        obj.updated_by_username = request.user.get_username()
        super().save_model(request, obj, form, change)


def _log_read(user, records, what: str) -> None:
    content_type = ContentType.objects.get_for_model(AssistantTurnRecord)
    LogEntry.objects.bulk_create(
        LogEntry(
            user_id=user.pk,
            content_type=content_type,
            object_id=str(record.pk),
            object_repr=str(record)[:200],
            action_flag=CHANGE,
            change_message=what,
        )
        for record in records
    )


@admin.register(AssistantTurnRecord)
class AssistantTurnRecordAdmin(admin.ModelAdmin):
    """Read-only; the list shows who and when, a record's page its contents."""

    list_display = [
        "started_at",
        "username",
        "user_id",
        "destination_label",
        "model",
        "status",
        "project_ref",
        "ended_at",
    ]
    list_filter = ["status", "destination_label", "started_at"]
    date_hierarchy = "started_at"
    search_fields = [
        "username",
        "=user_id",
        "destination_label",
        "model",
        "=destination_id",
    ]
    fields = [
        *list_display,
        "turn_id",
        "provider",
        "api_base",
        "destination_id",
        "approved_by",
        "approved_at",
        "error",
        "masked",
        "prompt",
        "reply",
        "rounds_text",
        "tool_calls_text",
        "images_shown",
    ]
    actions = ["export"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        # Past its period a record is out of reach, even when the purge is late.
        return unexpired(super().get_queryset(request))

    def has_export_permission(self, request) -> bool:
        return request.user.has_perm("llm_app.export_assistantturnrecord")

    def get_object(self, request, object_id, from_field=None):
        record = super().get_object(request, object_id, from_field)
        if record is not None and self.has_view_permission(request, record):
            _log_read(request.user, [record], "Viewed.")
        return record

    @admin.display(description="Requests to the model and replies")
    def rounds_text(self, obj):
        return _pre(resolved(obj.rounds))

    @admin.display(description="Tool calls and results")
    def tool_calls_text(self, obj):
        return _pre(obj.tool_calls)

    @admin.display(description="Attached images")
    def images_shown(self, obj):
        return format_html_join(
            "",
            '<figure><img src="{}" alt="" style="max-width:40rem">'
            "<figcaption>sha256:{}</figcaption></figure>",
            ((url, digest) for digest, url in obj.images.items()),
        )

    @admin.action(
        description="Export the selected records (JSON Lines)", permissions=["export"]
    )
    def export(self, request, queryset):
        records = list(unexpired(queryset))
        _log_read(request.user, records, "Exported.")
        names = [field.name for field in AssistantTurnRecord._meta.fields]
        lines = (
            json.dumps(
                {name: getattr(record, name) for name in names},
                ensure_ascii=False,
                default=str,
            )
            + "\n"
            for record in records
        )
        response = HttpResponse(
            "".join(lines), content_type="application/x-ndjson; charset=utf-8"
        )
        stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
        response["Content-Disposition"] = (
            f'attachment; filename="assistant-turn-records-{stamp}.jsonl"'
        )
        response["Cache-Control"] = "no-store"
        return response


def _pre(value) -> str:
    return format_html(
        '<pre style="white-space:pre-wrap">{}</pre>',
        json.dumps(value, ensure_ascii=False, indent=1),
    )


# EOF
