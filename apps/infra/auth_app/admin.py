from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User

from .models import (
    AccountSwitchEvent,
    ConnectorClient,
    EmailVerification,
    LoginHistory,
    MailDeliveryAttempt,
    UserProfile,
)


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = "Profile"
    fieldsets = (
        (
            "Profile Information",
            {"fields": ("profession", "research_field", "institution", "bio")},
        ),
        (
            "Verification",
            {"fields": ("is_academic_verified",), "classes": ("collapse",)},
        ),
        (
            "Preferences",
            {
                "fields": ("email_notifications", "weekly_digest"),
                "classes": ("collapse",),
            },
        ),
        (
            "Activity",
            {
                "fields": (
                    "last_login_at",
                    "total_login_count",
                    "profile_completed",
                    "profile_completion_date",
                ),
                "classes": ("collapse",),
            },
        ),
    )
    readonly_fields = (
        "is_academic_verified",
        "profile_completed",
        "profile_completion_date",
        "last_login_at",
    )


class UserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)

    def get_inline_instances(self, request, obj=None):
        if not obj:
            return list()
        return super().get_inline_instances(request, obj)

    # Deleting a user in the admin removes every artifact (workspace, Gitea,
    # Clew store, sessions) and leaves an AccountDeletion audit record,
    # exactly like the self-service deletion; a plain row delete would orphan
    # them. Failures are raised so the admin sees them, never swallowed.
    def delete_model(self, request, obj):
        from apps.infra.accounts_app.models import AccountDeletion
        from apps.infra.accounts_app.services.account_deletion import (
            delete_user_account,
        )

        delete_user_account(
            obj, requested_by=request.user, source=AccountDeletion.Source.ADMIN
        )

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self.delete_model(request, obj)


@admin.register(EmailVerification)
class EmailVerificationAdmin(admin.ModelAdmin):
    list_display = ("email", "code", "is_verified", "created_at", "expires_at")
    list_filter = ("is_verified", "created_at")
    search_fields = ("email", "user__username")
    readonly_fields = ("created_at", "verified_at")

    def has_change_permission(self, request, obj=None):
        # Make email verifications read-only after creation
        return False


@admin.register(LoginHistory)
class LoginHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "timestamp",
        "login_method",
        "success",
        "ip_address",
        "short_user_agent",
    )
    list_filter = ("success", "login_method", "timestamp")
    search_fields = ("user__username", "user__email", "ip_address")
    readonly_fields = (
        "user",
        "timestamp",
        "ip_address",
        "user_agent",
        "login_method",
        "success",
        "failure_reason",
    )
    date_hierarchy = "timestamp"
    ordering = ["-timestamp"]

    def short_user_agent(self, obj):
        """Show truncated user agent"""
        if obj.user_agent:
            return (
                obj.user_agent[:50] + "..."
                if len(obj.user_agent) > 50
                else obj.user_agent
            )
        return "-"

    short_user_agent.short_description = "Device/Browser"

    def has_add_permission(self, request):
        return False  # Logins are logged automatically

    def has_change_permission(self, request, obj=None):
        return False  # Login history should not be editable

    def has_delete_permission(self, request, obj=None):
        # Only superusers can delete login history (for GDPR requests)
        return request.user.is_superuser


# Re-register UserAdmin
admin.site.unregister(User)
admin.site.register(User, UserAdmin)


@admin.register(MailDeliveryAttempt)
class MailDeliveryAttemptAdmin(admin.ModelAdmin):
    """Read-only: rows are written by apps.infra.auth_app.mail_delivery."""

    list_display = (
        "created_at",
        "purpose",
        "ok",
        "reason",
        "smtp_code",
        "tries",
        "recipient_domain",
    )
    list_filter = ("ok", "purpose", "reason")
    date_hierarchy = "created_at"
    readonly_fields = list_display

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AccountSwitchEvent)
class AccountSwitchEventAdmin(admin.ModelAdmin):
    """Read-only audit trail: rows are written by account_switching.service."""

    list_display = (
        "created_at",
        "action",
        "actor_username",
        "target_username",
        "reason",
        "ip_address",
    )
    list_filter = ("action",)
    search_fields = ("actor_username", "target_username")
    date_hierarchy = "created_at"
    readonly_fields = list_display + ("user_agent",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.action(
    description="Revoke: delete the client and every token it holds",
    permissions=("delete",),
)
def revoke_connector_clients(modeladmin, request, queryset):
    count = 0
    for client in queryset.select_related("application"):
        client.application.delete()  # cascades tokens, grants and the row
        count += 1
    modeladmin.message_user(request, f"Revoked {count} connector client(s).")


@admin.register(ConnectorClient)
class ConnectorClientAdmin(admin.ModelAdmin):
    """Staff list and revoke self-registered MCP connector clients."""

    list_display = (
        "client_name",
        "client_id",
        "redirect_host_list",
        "registered_ip",
        "registered_at",
        "last_used_at",
    )
    search_fields = ("application__name", "application__client_id", "registered_ip")
    date_hierarchy = "registered_at"
    actions = (revoke_connector_clients,)
    readonly_fields = ("application", "registered_ip", "registered_at", "last_used_at")

    @admin.display(description="Client name")
    def client_name(self, obj):
        return obj.application.name

    @admin.display(description="Client id")
    def client_id(self, obj):
        return obj.application.client_id

    @admin.display(description="Redirect hosts")
    def redirect_host_list(self, obj):
        return ", ".join(obj.redirect_hosts)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def delete_model(self, request, obj):
        obj.application.delete()

    def delete_queryset(self, request, queryset):
        revoke_connector_clients(self, request, queryset)
