"""eFootball identity defaults: the in-game User ID identifies a player; KONAMI ID is optional.

Data only. Changes field rules, never a player's stored values or identity keys.
"""
from django.db import migrations


def apply(apps, schema_editor):
    fields = apps.get_model('games', 'GamePlayerIdentityConfig').objects.filter(game__slug__startswith='efootball')
    with_user_id = list(fields.filter(field_name='user_id').values_list('game_id', flat=True))
    # Only where a User ID field exists, so no game is left without a required identifier.
    fields.filter(game_id__in=with_user_id, field_name='user_id').update(is_required=True)
    fields.filter(game_id__in=with_user_id, field_name='konami_id').update(
        is_required=False, display_name='KONAMI ID', placeholder='',
        help_text='Optional account-linking ID. Never share your KONAMI password or codes.')
    # Placeholders are neutral: a stored example must not look like a real person's handle or team.
    fields.filter(field_name='user_id').update(placeholder='ABCD-123-456-789')
    fields.filter(field_name='username').update(placeholder='')
    fields.filter(field_name='team_name').update(display_name='Dream Team name', placeholder='')
    fields.filter(game_id__in=with_user_id, field_name__in=('username', 'team_name')).update(is_required=False)


class Migration(migrations.Migration):
    dependencies = [('games', '0014_rename_games_media_status_elig_idx_games_media_status_21cd18_idx_and_more')]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
