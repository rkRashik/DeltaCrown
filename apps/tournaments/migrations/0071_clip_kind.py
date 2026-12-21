from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tournaments', '0070_clip_access_policy'),
    ]

    operations = [
        migrations.AddField(
            model_name='clipsubmission',
            name='kind',
            field=models.CharField(choices=[('clip', 'Short clip'), ('highlight', 'Highlight'), ('full_match', 'Full match')], default='clip', max_length=16),
        ),
    ]
