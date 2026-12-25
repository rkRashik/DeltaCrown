from django.conf import settings
from django.db import models


class DailyVisit(models.Model):
    """One row per visitor per day, sent by a small browser script so most bots never count."""

    day = models.DateField(db_index=True)
    visitor = models.CharField(max_length=32)  # salted hash of the day, IP and browser; the IP itself is never stored
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    landing = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "visitor"], name="uniq_daily_visitor")]

    def __str__(self):
        return f"{self.day} {self.visitor[:8]}"


class StaffTwoFactor(models.Model):
    """Authenticator-app sign-in step for staff (time-based codes, RFC 6238) with one-time recovery codes."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_two_factor")
    secret = models.CharField(max_length=64)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    recovery_codes = models.JSONField(default=list, blank=True)  # sha256 hashes; a used code is removed
    last_step = models.BigIntegerField(default=0)  # newest accepted 30-second step, so a code works once
    method = models.CharField(max_length=8, default="app", choices=[("app", "Authenticator app"), ("email", "Email code")])
    email_code = models.CharField(max_length=64, blank=True, default="")  # sha256 of the last emailed code
    email_code_expires = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Two-step sign-in for {self.user}"
