from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tournaments", "0073_clip_review")]
    operations = [
        migrations.AddField(
            model_name="clipsubmission",
            name="youtube_video_id",
            field=models.CharField(max_length=11, blank=True, null=True),
        ),
    ]
