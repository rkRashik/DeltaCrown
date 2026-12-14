from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("user_profile", "0048_alter_communitypreferences_id")]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="google_avatar_url",
            # Keep the database default for inserts from the previous live revision.
            field=models.URLField(blank=True, default="", db_default="", editable=False, max_length=2048),
        ),
    ]
