from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tournaments", "0072_clip_is_published"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField("clipsubmission", "metadata_requested_at", models.DateTimeField(null=True, blank=True)),
        migrations.AddField("clipsubmission", "duration_ms", models.PositiveBigIntegerField(null=True, blank=True)),
        migrations.AddField("clipsubmission", "drive_filename", models.CharField(max_length=255, null=True, blank=True)),
        migrations.AddField("clipsubmission", "display_title", models.CharField(max_length=255, null=True, blank=True)),
        migrations.AddField("clipsubmission", "reviewed_at", models.DateTimeField(null=True, blank=True)),
        migrations.AddField("clipsubmission", "reviewed_by", models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")),
    ]
