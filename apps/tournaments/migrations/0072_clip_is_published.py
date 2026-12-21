from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tournaments', '0071_clip_kind'),
    ]

    operations = [
        migrations.AddField(
            model_name='clipsubmission',
            name='is_published',
            field=models.BooleanField(default=False, help_text='Plays on the public match page through the OwnLobby player'),
        ),
    ]
