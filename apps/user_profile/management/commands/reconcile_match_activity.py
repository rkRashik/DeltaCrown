"""
Find match wins and losses credited to the wrong account and, only when told to, correct them.

Matches are never changed. Dry run by default:

    manage.py reconcile_match_activity [--report report.json]
    manage.py reconcile_match_activity --apply --backup-file rows.json --confirm-database <name>
    manage.py reconcile_match_activity --rollback rows.json --confirm-database <name>

A database that is not on this machine also needs --allow-remote.

The old defect wrote the number stored on the match (a team, lobby or registration id) as a user id. A row is only
changed when it shows exactly that pattern and the match's participants identify it as wrong. Everything else is
listed for a person to review. Profile statistics are compared and reported, never written.
"""
import json
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils.dateparse import parse_datetime

from apps.organizations.models.membership import TeamMembership
from apps.tournaments.models import Match, Tournament
from apps.tournaments.services.result_identity import AmbiguousParticipant, participant_name, resolve_registration
from apps.user_profile.models import UserProfileStats
from apps.user_profile.models.activity import EventType, UserActivity

# event -> (match field holding this player's number, field holding the opponent's)
SIDES = {EventType.MATCH_WON: ('winner_id', 'loser_id'), EventType.MATCH_LOST: ('loser_id', 'winner_id')}
FINISHED = (Match.COMPLETED, Match.FORFEIT)
FIELDS = ('id', 'user_id', 'event_type', 'timestamp', 'metadata', 'source_model', 'source_id', 'created_at')
LOCAL_HOSTS = ('', 'localhost', '127.0.0.1', '::1')


def solo_user(match, participant_id):
    """(user id, '') of the Solo entrant a stored number names, or (None, why it cannot be decided)."""
    try:
        reg = resolve_registration(match.tournament, participant_id, participant_name(match, participant_id),
                                   strict=True)
    except AmbiguousParticipant:
        return None, 'the number fits two entrants'
    if not reg or not reg.user_id:
        return None, 'no registration for the number'
    return reg.user_id, ''


def judge(row, match):
    """(verdict, correct user id, reason); verdict is ok, remove, move or review."""
    if match is None:
        return 'review', None, 'match no longer exists'
    if match.is_deleted or match.state not in FINISHED:
        return 'review', None, 'match is deleted or not finished'
    stored = getattr(match, SIDES[row.event_type][0])
    if not stored:
        return 'review', None, 'match has no result on this side'
    mis_credit = row.user_id == stored
    if match.tournament.participation_type != Tournament.SOLO:
        if mis_credit:
            return 'remove', None, 'team result credited to the account sharing the team number'
        return 'review', None, 'team match event that the known defect does not explain'
    user_id, reason = solo_user(match, stored)
    if user_id is None:
        return 'review', None, reason
    if row.user_id == user_id:
        return 'ok', user_id, ''
    if not mis_credit:
        return 'review', None, 'credited account differs and the known defect does not explain it'
    if match.tournament.format == Tournament.BATTLE_ROYALE:
        return 'remove', None, 'lobby result credited to an account outside it'
    return 'move', user_id, 'result credited to the account sharing the registration number'


def scan():
    rows = list(UserActivity.objects.filter(source_model='match', event_type__in=SIDES).order_by('id'))
    matches = Match._base_manager.select_related('tournament').in_bulk({row.source_id for row in rows})
    changes, review = [], []
    for row in rows:
        match = matches.get(row.source_id)
        verdict, user_id, reason = judge(row, match)
        if verdict == 'ok':
            continue
        entry = {'activity_id': row.id, 'match_id': row.source_id, 'event': row.event_type,
                 'credited_user_id': row.user_id, 'reason': reason}
        if verdict == 'review':
            review.append(entry)
            continue
        entry.update(action=verdict, correct_user_id=user_id)
        if verdict == 'move':
            entry['opponent_user_id'] = solo_user(match, getattr(match, SIDES[row.event_type][1]))[0]
        changes.append(entry)
    return len(rows), changes, review


def stats_differences():
    """Stored profile match totals that disagree with the participants of the finished matches."""
    played, won, teams, undecided = Counter(), Counter(), {}, 0
    finished = Match._base_manager.filter(state__in=FINISHED, is_deleted=False).select_related('tournament')
    for match in finished.iterator():
        for number in {match.participant1_id, match.participant2_id} - {None}:
            if match.tournament.participation_type == Tournament.SOLO:
                user_id = solo_user(match, number)[0]
                users = [user_id] if user_id else []
                undecided += not users
            else:
                if number not in teams:
                    teams[number] = list(TeamMembership.objects.filter(
                        team_id=number, status='ACTIVE').values_list('user_id', flat=True))
                users = teams[number]
            for user_id in users:
                played[user_id] += 1
                won[user_id] += number == match.winner_id
    differences = [
        {'user_id': user_id, 'stored': [stored_played, stored_won], 'from_matches': [played[user_id], won[user_id]]}
        for user_id, stored_played, stored_won in UserProfileStats.objects.values_list(
            'user_profile__user_id', 'matches_played', 'matches_won').order_by('user_profile__user_id')
        if (stored_played, stored_won) != (played[user_id], won[user_id])
    ]
    return {'differences': differences, 'undecided_participants': undecided}


@transaction.atomic
def apply_changes(changes, backup):
    ids = [change['activity_id'] for change in changes]
    originals = list(UserActivity.objects.select_for_update().filter(id__in=ids).values(*FIELDS))
    record = {'database': connection.settings_dict['NAME'], 'changes': changes, 'removed': originals, 'created': []}
    by_id = {row['id']: row for row in originals}
    # QuerySet.delete bypasses the model's append-only guard on purpose; the backup keeps the originals.
    UserActivity.objects.filter(id__in=ids).delete()
    for change in changes:
        old = by_id[change['activity_id']]
        if change['action'] != 'move':
            continue
        metadata = {**old['metadata'], 'opponent_id': change['opponent_user_id'], 'reconciled_from': old['id']}
        new = UserActivity.objects.create(
            user_id=change['correct_user_id'], event_type=old['event_type'], metadata=metadata,
            source_model=old['source_model'], source_id=old['source_id'])
        UserActivity.objects.filter(id=new.id).update(timestamp=old['timestamp'])
        record['created'].append(new.id)
    # Written inside the transaction: no backup, no change.
    backup.write_text(json.dumps(record, indent=1, default=str), encoding='utf-8')
    return len(originals), len(record['created'])


@transaction.atomic
def roll_back(record):
    UserActivity.objects.filter(id__in=record['created']).delete()
    present = set(UserActivity.objects.filter(
        id__in=[row['id'] for row in record['removed']]).values_list('id', flat=True))
    rows = [row for row in record['removed'] if row['id'] not in present]
    UserActivity.objects.bulk_create([UserActivity(**row) for row in rows])
    for row in rows:  # auto_now_add overwrote both dates
        UserActivity.objects.filter(id=row['id']).update(
            timestamp=parse_datetime(row['timestamp']), created_at=parse_datetime(row['created_at']))
    return len(rows)


class Command(BaseCommand):
    help = 'Report (dry run by default) and correct match wins/losses credited to the wrong account.'

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument('--apply', action='store_true', help='Write the proposed changes.')
        mode.add_argument('--rollback', metavar='FILE', help='Restore the rows saved by --apply.')
        parser.add_argument('--report', metavar='FILE', help='Also save the full dry-run report as JSON.')
        parser.add_argument('--backup-file', metavar='FILE', help='Required with --apply; must not exist yet.')
        parser.add_argument('--confirm-database', metavar='NAME', help='Required to write: the database name.')
        parser.add_argument('--allow-remote', action='store_true', help='Permit writing to a non-local database.')

    def _authorize(self, options):
        name, host = connection.settings_dict['NAME'], connection.settings_dict.get('HOST') or ''
        if options['confirm_database'] != name:
            raise CommandError(f'Refusing to write: pass --confirm-database {name} to target this database.')
        if host not in LOCAL_HOSTS and not options['allow_remote']:
            raise CommandError(f'Refusing to write to {host}: this needs explicit authorization (--allow-remote).')

    def handle(self, *args, **options):
        if options['rollback']:
            self._authorize(options)
            record = json.loads(Path(options['rollback']).read_text(encoding='utf-8'))
            if record['database'] != connection.settings_dict['NAME']:
                raise CommandError(f"That backup belongs to database {record['database']}.")
            self.stdout.write(f'Restored {roll_back(record)} rows.')
            return

        backup = None
        if options['apply']:
            self._authorize(options)
            if not options['backup_file'] or Path(options['backup_file']).exists():
                raise CommandError('--apply needs --backup-file pointing at a new file.')
            backup = Path(options['backup_file'])

        scanned, changes, review = scan()
        report = {'database': connection.settings_dict['NAME'], 'scanned': scanned, 'changes': changes,
                  'review': review, 'stats': stats_differences()}
        if options['report']:
            Path(options['report']).write_text(json.dumps(report, indent=1), encoding='utf-8')
        for entry in changes:
            target = f" -> user {entry['correct_user_id']}" if entry['action'] == 'move' else ''
            self.stdout.write(f"{entry['action']}: activity {entry['activity_id']} (match {entry['match_id']}, "
                              f"{entry['event']}, user {entry['credited_user_id']}){target}: {entry['reason']}")
        self.stdout.write(f"Scanned {scanned} match events: {len(changes)} to change, {len(review)} to review; "
                          f"{len(report['stats']['differences'])} stored statistics differ from their matches.")

        if not backup:
            self.stdout.write('Dry run: nothing was written.')
        elif changes:
            removed, created = apply_changes(changes, backup)
            self.stdout.write(f'Removed {removed} rows, created {created}. Backup: {backup}')
        else:
            self.stdout.write('Nothing to change.')
