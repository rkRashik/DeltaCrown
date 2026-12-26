"""eFootball entries saved with the Konami sign-in ID as the public name get the player's in-game name instead."""
from django.db import migrations


def apply(apps, schema_editor):
    for entry in apps.get_model('user_profile', 'GameProfile').objects.exclude(metadata__konami_id=None).select_related('user'):
        meta = entry.metadata or {}
        private = str(meta.get('konami_id') or '').strip().lower()
        if not private or private not in ((entry.ign or '').strip().lower(), (entry.in_game_name or '').strip().lower()):
            continue
        name = next((str(value).strip() for value in (meta.get('username'), meta.get('ign'), meta.get('user_id'), entry.user.username)
                     if value and str(value).strip().lower() != private), '')
        type(entry).objects.filter(pk=entry.pk).update(ign=name[:64], in_game_name=name[:100])


class Migration(migrations.Migration):
    dependencies = [('user_profile', '0049_userprofile_google_avatar_url')]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
