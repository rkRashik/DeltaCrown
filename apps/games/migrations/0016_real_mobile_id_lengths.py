"""Mobile game IDs: accept the lengths real accounts have.

Call of Duty: Mobile UIDs are 10 to 20 digits, but only a 10-digit one was accepted; older PUBG Mobile, Free Fire
and MLBB accounts have shorter numbers. Data only: a rule changed by hand in the admin is left alone.
"""
from django.db import migrations

RULES = [  # field, old pattern, shortest, longest, name, help text
    ('codm_uid', r'^6\d{9}$', 10, 20, 'UID', 'The UID under your name on your COD Mobile player profile'),
    ('player_id', r'^\d{9,12}$', 5, 12, 'ID', None),
    ('game_id', r'^\d{8,12}$', 6, 12, 'Account ID', None),
    ('server_id', r'^\d{4,6}$', 3, 6, 'Server ID', None),
]


def apply(apps, schema_editor):
    fields = apps.get_model('games', 'GamePlayerIdentityConfig').objects
    for name, old, low, high, label, help_text in RULES:
        values = {'validation_regex': rf'^\d{{{low},{high}}}$', 'min_length': low, 'max_length': high,
                  'validation_error_message': f'{label} must be {low} to {high} digits, numbers only'}
        if help_text:
            values.update(help_text=help_text, placeholder='')
        fields.filter(field_name=name, validation_regex=old).update(**values)


class Migration(migrations.Migration):
    dependencies = [('games', '0015_efootball_casual_identity_defaults')]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
