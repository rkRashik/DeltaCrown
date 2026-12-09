"""Seed the owner acceptance (UAT) environment. Refuses to run anywhere but deltacrown.settings_uat.

Creates one organizer, eight synthetic players (some with accounts, some to sign up fresh), a Solo cup, a Duo cup
and a draft cup. It does NOT register any player: the owner does that by hand. ``--reset`` first empties the UAT
database, the sign-in inbox and uploaded evidence, so the rehearsal can be repeated.
"""
import secrets
import shutil
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

ORGANIZER = {'key': 'organizer', 'label': 'Organizer', 'email': 'uat-organizer@example.test', 'username': 'uat_organizer'}
PLAYERS = [
    {'key': f'p{i}', 'label': f'Player {i}', 'email': f'uat-player{i}@example.test', 'username': f'uat_player{i}',
     'ign': f'UAT Player {i}', 'game_id': f'UATP-000-000-{i:03d}', 'exists': i <= 4}
    for i in range(1, 9)
]


class Command(BaseCommand):
    help = 'Seed the UAT rehearsal data (UAT settings only).'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true', help='Empty the UAT database, inbox and uploads first.')

    def handle(self, *args, **opts):
        if not getattr(settings, 'UAT_MODE', False) or connection.settings_dict['NAME'] != 'ownlobby_uat_test':
            raise CommandError('seed_uat only runs with --settings=deltacrown.settings_uat on the ownlobby_uat_test database.')
        if opts['reset']:
            call_command('flush', interactive=False, verbosity=0)
            shutil.rmtree(settings.UAT_OUTBOX, ignore_errors=True)
            shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        password = secrets.token_urlsafe(9)
        organizer = self._users(password)
        game = self._game()
        cups = self._cups(organizer, game)
        self._files(password, cups)
        self.stdout.write(self.style.SUCCESS('UAT seeded: organizer, 8 player identities, Solo/Duo/Draft cups. Nobody is registered yet.'))

    def _users(self, password):
        User = get_user_model()
        now = timezone.now()
        organizer, _ = User.objects.get_or_create(email=ORGANIZER['email'], defaults=dict(
            username=ORGANIZER["username"], is_staff=True, is_superuser=True, is_verified=True, email_verified_at=now))
        organizer.set_password(password)
        organizer.save()
        for p in PLAYERS:
            if p['exists']:
                user, created = User.objects.get_or_create(email=p['email'], defaults=dict(
                    username=p['username'], is_verified=True, email_verified_at=now))
                if created:
                    user.set_unusable_password()
                    user.save()
        return organizer

    def _game(self):
        from apps.games.models import GamePlayerIdentityConfig
        from apps.games.models.game import Game
        game, _ = Game.objects.get_or_create(slug='efootball', defaults=dict(
            name='eFootball', display_name='eFootball', short_code='EFB', category='SPORTS', game_type='SOLO'))
        rows = [
            dict(field_name='user_id', display_name='eFootball User ID', is_required=True, is_immutable=True,
                 validation_regex=r'^[A-Z]{4}-\d{3}-\d{3}-\d{3}$', validation_error_message='Format: XXXX-XXX-XXX-XXX',
                 max_length=19, placeholder='ABCD-123-456-789', order=2),
            dict(field_name='username', display_name='In-game name', is_required=False, max_length=32, order=3),
            dict(field_name='platform', display_name='Platform', field_type='SELECT', is_required=True, order=6),
        ]
        for row in rows:
            GamePlayerIdentityConfig.objects.get_or_create(game=game, field_name=row['field_name'], defaults=row)
        return game

    def _cups(self, organizer, game):
        from apps.tournaments.models import Tournament
        from apps.tournaments.models.join_link import TournamentJoinLink
        from apps.tournaments.services import competition_service as cs
        from apps.tournaments.services import duo_service as duo
        now = timezone.now()
        specs = [
            ('uat-solo-cup', 'UAT Solo Cup', 8, Tournament.REGISTRATION_OPEN, False),
            ('uat-duo-cup', 'UAT Duo Cup', 4, Tournament.REGISTRATION_OPEN, True),
            ('uat-draft-cup', 'UAT Draft Cup', 8, Tournament.DRAFT, False),
        ]
        cups = []
        for slug, name, cap, status, is_duo in specs:
            t, created = Tournament.objects.get_or_create(slug=slug, defaults=dict(
                name=name, description=f'Rehearsal tournament ({name}). Synthetic data only.', game=game, organizer=organizer,
                format='single_elimination', participation_type=Tournament.SOLO, min_participants=2, max_participants=cap,
                status=status, registration_start=now - timedelta(days=1), registration_end=now + timedelta(days=5),
                tournament_start=now - timedelta(hours=1),  # already "started": the Start button works in the rehearsal
                platform=Tournament.MOBILE))
            if created and status != Tournament.DRAFT:
                TournamentJoinLink.objects.create(tournament=t, label='UAT', created_by=organizer)
            if created and slug != 'uat-draft-cup':
                duo.set_duo(t, is_duo)
                cs.set_config(t, pool_size=4 if is_duo else 8, final_ops=cs.FRIEND, lobby=False, evidence='optional')
            cups.append(t)
        return cups

    def _files(self, password, cups):
        base = settings.UAT_DIR
        base.mkdir(parents=True, exist_ok=True)
        phone = __import__('os').environ.get('UAT_PHONE_URL', 'http://<laptop-ip>:8765')
        key = settings.UAT_ACCESS_KEY
        rows = '\n'.join(f"| {p['label']} | {p['email']} | {p['ign']} | `{p['game_id']}` | {'has an account' if p['exists'] else 'new (sign up)'} |" for p in PLAYERS)
        (base / 'CREDENTIALS.md').write_text(f"""# UAT credentials (synthetic, private, never commit)

Access key (asked once per browser, any user name): `{key}`
Laptop: http://localhost:8765/__uat__/   Phone (same Wi-Fi): {phone}/__uat__/

Organizer: {ORGANIZER['email']} / password `{password}` (or use "Sign in as" on the console)

| Player | Email | In-game name | eFootball User ID | Account |
|---|---|---|---|---|
{rows}

Players sign in with an emailed code. Read it at /__uat__/inbox/ (nothing is really sent).
""", encoding='utf-8')
        guide = settings.BASE_DIR / 'ops/uat/UAT_GUIDE.md'
        if guide.exists():
            shutil.copyfile(guide, base / 'UAT_GUIDE.md')
        (base / 'google-form-responses.csv').write_text(
            'Email,User ID,Username,Messenger name\nuat-form1@example.test,UATF-000-000-001,Form Player 1,Form One\n'
            'uat-form2@example.test,UATF-000-000-002,Form Player 2,Form Two\nuat-form3@example.test,BADID,Form Player 3,Form Three\n',
            encoding='utf-8')
