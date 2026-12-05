from django.conf import settings
from django.db import models


class DeletionRequest(models.Model):
    """A scheduled account deletion, cancelled automatically if the user logs in."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='deletion_request',
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    effective_at = models.DateTimeField(db_index=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-requested_at']

    def __str__(self):
        return '%s deletes at %s' % (self.user, self.effective_at.strftime('%Y-%m-%d'))

    @property
    def is_active(self):
        return self.cancelled_at is None and self.effective_at > self.requested_at


class DataExportRequest(models.Model):
    """Audit row for each export, so a large download is not repeatable forever."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='export_requests',
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    row_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']