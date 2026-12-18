"""A request for staff to decide whether an email domain qualifies for the Academic plan.

When the domain rules (``data/academic_domains.json``) cannot tell, the answer
is "unknown" and the account holder can ask for a manual review. Staff decide
in the Django admin; the decision applies to that DOMAIN at once
(``academic_eligibility``), so colleagues from the same institution are not
asked again. Staff may also add the domain to the data file afterwards.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class AcademicReviewRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="academic_review_requests",
    )
    #: The account email at the time of the request (the one reviewed).
    email = models.EmailField()
    #: Lower-case domain of ``email``; the decision applies to it.
    domain = models.CharField(max_length=253, db_index=True)
    #: Optional context from the requester (institution name, role).
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        app_label = "public_app"
        ordering = ["-created_at"]
        constraints = [
            # One open request per account and domain: asking twice adds nothing.
            models.UniqueConstraint(
                fields=["user", "domain"],
                condition=models.Q(status="pending"),
                name="academic_review_one_pending_per_user_domain",
            )
        ]

    def __str__(self) -> str:
        return f"{self.domain} ({self.status})"
