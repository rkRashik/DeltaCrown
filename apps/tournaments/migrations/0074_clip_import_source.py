from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tournaments", "0073_clip_review")]
    operations = [
        migrations.AlterField(
            "clipsubmission", "source",
            models.CharField(max_length=24, default="hub", choices=[
                ("organizer_import", "Organizer import"), ("hub", "Tournament Hub"),
                ("match_room", "Match Room"), ("guest_link", "Guest Link"),
            ]),
        ),
    ]
