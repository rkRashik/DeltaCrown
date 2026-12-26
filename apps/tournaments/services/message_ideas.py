"""What an organizer may want to tell people right now, and who would get it (TCR-41). Read-only."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.tournaments.models import Match, Registration, TournamentAnnouncement, TournamentResult
from apps.tournaments.services import bracket_view_model
from apps.tournaments.services.notification_service import TournamentNotificationService
from apps.tournaments.services.participant_identity import ParticipantIdentityService

PLAYING = (Registration.CONFIRMED, Registration.AUTO_APPROVED)
OUT = (Registration.REJECTED, Registration.CANCELLED, Registration.NO_SHOW, Registration.DRAFT)
UNPAID = (Registration.SUBMITTED, Registration.PENDING)
OPEN = (Match.SCHEDULED, Match.CHECK_IN, Match.READY)
LATE_AFTER = timedelta(minutes=30)


class Context:
    """The event as it stands: who is where, what is played next and what is late."""

    def __init__(self, tournament, now=None):
        self.tournament, self.now = tournament, now or timezone.now()
        self.zone = ZoneInfo(tournament.timezone_name or 'Asia/Dhaka')
        self.people = {}  # sign-up -> user ids
        for reg in Registration.objects.filter(tournament=tournament, is_deleted=False).exclude(status__in=OUT):
            self.people[reg] = [reg.user_id] if reg.user_id else list(TournamentNotificationService._iter_lineup_user_ids(reg))
        self.by_side = {reg.user_id or reg.team_id: users for reg, users in self.people.items() if reg.status in PLAYING}
        matches = [m for m in Match.objects.filter(tournament=tournament, is_deleted=False, state__in=(*OPEN, Match.LIVE)).order_by('scheduled_time', 'id')
                   if self._is_lobby(m) or (m.participant1_id and m.participant2_id)]
        self.live = [m for m in matches if m.state == Match.LIVE]
        waiting = [m for m in matches if m.state != Match.LIVE and m.scheduled_time]
        self.late = [m for m in waiting if m.scheduled_time < self.now - LATE_AFTER]
        coming = [m for m in waiting if m.scheduled_time >= self.now - LATE_AFTER]
        self.next = [m for m in coming if self.day(m.scheduled_time) == self.day(coming[0].scheduled_time)]
        self.names = ParticipantIdentityService.names(tournament, {p for m in matches for p in (m.participant1_id, m.participant2_id) if p})

    @staticmethod
    def _is_lobby(match):
        return isinstance(match.lobby_info, dict) and bool(match.lobby_info.get('br_session'))

    # Words

    def clock(self, when):
        return f'{when.astimezone(self.zone):%I:%M %p}'.lstrip('0')

    def day(self, when):
        gap = (when.astimezone(self.zone).date() - self.now.astimezone(self.zone).date()).days
        return {0: 'today', 1: 'tomorrow'}.get(gap) or f'on {self.date(when)}'

    def date(self, when):
        """For texts that stay on the event page, where "today" would soon be wrong."""
        local = when.astimezone(self.zone)
        return f'{local:%A} {local.day} {local:%b}'

    def title(self, match):
        a, b = ParticipantIdentityService.sides(match, self.names)
        return f'{a} v {b}' if b else a

    # People

    def users(self, *statuses, checked_in=None):
        return {uid for reg, users in self.people.items() for uid in users
                if (not statuses or reg.status in statuses) and (checked_in is None or bool(reg.checked_in) == checked_in)}

    def in_matches(self, matches):
        """{user id: (their own line, their match page)}, for the first of these matches each of them plays."""
        found = {}
        for match in matches:
            sides = ParticipantIdentityService.sides(match, self.names)
            lobby = self._is_lobby(match)
            for pid, other in ([(pid, '') for pid in self.by_side] if lobby else
                               ((match.participant1_id, sides[1]), (match.participant2_id, sides[0]))):
                when = f'on {self.date(match.scheduled_time)} at {self.clock(match.scheduled_time)}'
                line = f'{sides[0]} starts {when}.' if lobby else f'You play {other} {when}.'
                for uid in self.by_side.get(pid, ()):
                    found.setdefault(uid, (line, f'/tournaments/{self.tournament.slug}/matches/{match.id}/'))
        return found

    def audience(self, key):
        """{user id: (their own first line, link)}. The line and link are empty when everyone gets the same message."""
        if key in ('playing', 'late'):
            return self.in_matches(self.next if key == 'playing' else self.late)
        users = {
            'all': lambda: self.users(),
            'registered': lambda: self.users(*PLAYING),
            'checked_in': lambda: self.users(*PLAYING, checked_in=True),
            'not_checked_in': lambda: self.users(*PLAYING, checked_in=False) if self.checkin_open else set(),
            'unpaid': lambda: self.users(*UNPAID) if self.tournament.has_entry_fee else set(),
        }[key]()
        return {uid: ('', '') for uid in users}

    @property
    def checkin_open(self):
        checkin = (self.tournament.config or {}).get('checkin') or {}
        return isinstance(checkin, dict) and bool(checkin.get('open'))


AUDIENCES = ('all', 'registered', 'checked_in', 'playing', 'late', 'not_checked_in', 'unpaid')


def round_name(tournament, matches):
    """The knockout round these matches belong to, when it is one round."""
    if not all(m.bracket_id for m in matches):
        return ''
    ids = {m.id for m in matches}
    for part in (bracket_view_model.build(tournament) or {}).get('rounds') or []:
        if ids <= {item.get('mid') for item in part.get('items') or []}:
            return part.get('name') or ''
    return ''


def _ideas(ctx):
    t, status = ctx.tournament, ctx.tournament.get_effective_status()
    if ctx.audience('late'):
        n = len(ctx.late)
        yield ('clock-alert', 'late', 'Your match is late', 'The match time has passed and there is no result yet. Please play now and send the result.',
               f'{n} {"match is" if n == 1 else "matches are"} past the start time without a result')
    if ctx.checkin_open and ctx.audience('not_checked_in'):
        yield ('user-check', 'not_checked_in', 'Please check in', 'Check-in is open. Check in now to keep your place.',
               f'{len(ctx.audience("not_checked_in"))} have not checked in yet')
    if ctx.next:
        n, day = len(ctx.next), ctx.day(ctx.next[0].scheduled_time)
        name = round_name(t, ctx.next)
        lines = [f'{ctx.clock(m.scheduled_time)}: {ctx.title(m)}' for m in ctx.next[:12]]
        if n > 12:
            lines.append(f'And {n - 12} more')
        yield ('swords', 'playing', f'{name or "Matches"}, {ctx.date(ctx.next[0].scheduled_time)}', '\n'.join(lines),
               f'{n} {"match" if n == 1 else "matches"} {day}, from {ctx.clock(ctx.next[0].scheduled_time)}')
    stream = t.stream_youtube_url or t.stream_twitch_url
    if ctx.live and stream:
        yield ('radio', 'all', 'We are live', f'{ctx.title(ctx.live[0])} is on now. Watch here: {stream}', 'A match is being played and you have a stream')
    if status == t.REGISTRATION_OPEN and t.registration_end and ctx.now < t.registration_end <= ctx.now + timedelta(days=3):
        left = t.max_participants - len(ctx.by_side)
        if left > 0:
            when = f'on {ctx.date(t.registration_end)} at {ctx.clock(t.registration_end)}'
            yield ('hourglass', '', 'Last chance to join', f'Sign-up closes {when}. {left} {"place is" if left == 1 else "places are"} left.', f'Sign-up closes {ctx.day(t.registration_end)}')
    if status in (t.REGISTRATION_OPEN, t.REGISTRATION_CLOSED) and ctx.audience('unpaid'):
        yield ('wallet', 'unpaid', 'Your place is not paid yet', 'Please pay the entry fee to keep your place. Open the event page to see how.',
               f'{len(ctx.audience("unpaid"))} signed up and did not pay yet')
    if status == t.REGISTRATION_CLOSED and not ctx.next and t.tournament_start > ctx.now:
        when = f'on {ctx.date(t.tournament_start)} at {ctx.clock(t.tournament_start)}'
        yield ('flag', 'registered', 'We start soon', f'The event starts {when}. Check your game ID and be ready on time.', f'The event starts {ctx.day(t.tournament_start)}')
    if status == t.COMPLETED:
        result = TournamentResult.objects.filter(tournament=t, is_deleted=False).select_related('winner').first()
        winner = result and result.winner and ParticipantIdentityService.names(t, [result.winner.user_id or result.winner.team_id])
        yield ('trophy', 'all', 'Thank you for playing',
               (f'{next(iter(winner.values()))} wins {t.name}! ' if winner else '') + 'All results are on the event page. See you at the next one.', 'The event is finished')


def build(tournament, now=None):
    """{'ideas': [...], 'audiences': {key: how many people}}. An idea goes away for a day once it is posted."""
    ctx = Context(tournament, now)
    said = set(TournamentAnnouncement.objects.filter(tournament=tournament, created_at__gte=ctx.now - timedelta(hours=20)).values_list('title', flat=True))
    return {
        'ideas': [{'icon': icon, 'notify': notify, 'title': title, 'message': message, 'why': why}
                  for icon, notify, title, message, why in _ideas(ctx) if title not in said],
        'audiences': {key: len(ctx.audience(key)) for key in AUDIENCES},
    }
