from django.db import migrations, models
from django.db.models import F


def split_money_from_coins(apps, schema_editor):
    """Prizes with money only used to keep the money in the coins column."""
    apps.get_model('tournaments', 'PrizeTransaction').objects.filter(
        notes__contains='coins=0.', coin_transaction_id__isnull=True, fiat_amount=0,
    ).update(fiat_amount=F('amount'), amount=0)


class Migration(migrations.Migration):

    dependencies = [
        ('tournaments', '0076_media_editor_role'),
    ]

    operations = [
        migrations.AddField(
            model_name='prizetransaction',
            name='fiat_amount',
            field=models.DecimalField(decimal_places=2, default=0, help_text="Money the organizer sends themselves, in the event's prize currency", max_digits=12),
        ),
        migrations.AddField(
            model_name='prizetransaction',
            name='item',
            field=models.CharField(blank=True, default='', help_text='Any other reward, in words', max_length=240),
        ),
        migrations.AlterField(
            model_name='prizetransaction',
            name='placement',
            field=models.CharField(help_text="A place ('1st', '4th'…), 'award:<award id>' or 'participation'", max_length=80),
        ),
        migrations.RunPython(split_money_from_coins, migrations.RunPython.noop),
    ]
