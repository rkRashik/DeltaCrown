"""Organization audit log: who changed what in organization settings."""
from django.conf import settings
from django.db import models


class OrganizationActivity(models.Model):
    organization = models.ForeignKey(
        'organizations.Organization', on_delete=models.CASCADE, related_name='activity')
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    action = models.CharField(max_length=40, db_index=True)
    summary = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'organizations_org_activity'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['organization', '-created_at'], name='orgact_org_created_idx')]

    def __str__(self):
        return f"{self.organization_id}: {self.summary}"

    @classmethod
    def record(cls, organization, actor_id, action, summary):
        # Logging must never break the action it describes.
        try:
            cls.objects.create(organization=organization, actor_id=actor_id, action=action, summary=summary[:255])
        except Exception:
            import logging
            logging.getLogger(__name__).warning("org activity not recorded", exc_info=True)
