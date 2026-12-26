"""Prizes after the event: who is due what, the event's coins, and handing them over (TCR-40).

The event's coins have no wallet of their own. Their ledger rows share one key prefix, so what is left is minus
their sum: adding coins takes them out of a wallet (-); returning them or sending a prize puts them into one (+).
"""
from __future__ import annotations

import re
from collections import defaultdict
from uuid import uuid4

from django.db import transaction
from django.db.models import Max, Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.economy.models import DeltaCrownTransaction, DeltaCrownWallet
from apps.economy.services import get_master_treasury, wallet_for
from apps.tournaments.models import GroupStanding, PrizeClaim, PrizeTransaction, Registration, Tournament, TournamentResult
from deltacrown.branding import brand_copy

MAX_COINS = 10_000_000
Reason = DeltaCrownTransaction.Reason
REASONS = {'1st': Reason.WINNER, '2nd': Reason.RUNNER_UP, '3rd': Reason.TOP4, '4th': Reason.TOP4}


class PrizeError(Exception):
    """A plain sentence for the organizer or the winner."""


def coins_text(amount) -> str:
    return f'{int(amount):,} {brand_copy("[[coins]]")}'


# ── The event's coins ─────────────────────────────────────────

def _ledger(tournament):
    return DeltaCrownTransaction.objects.filter(
        tournament_id=tournament.pk, idempotency_key__startswith=f'prizefund_{tournament.pk}_').order_by()


def coins_left(tournament) -> int:
    return -(_ledger(tournament).aggregate(s=Sum('amount'))['s'] or 0)


def _move(wallet_id, amount, tournament, actor, *, reason, key, note, registration_id=None):
    """One ledger row; saving it updates the wallet."""
    wallet = DeltaCrownWallet.objects.select_for_update().get(pk=wallet_id)
    if amount < 0 and not wallet.allow_overdraft and wallet.cached_balance + amount < 0:
        raise PrizeError(f'Your wallet has {coins_text(wallet.cached_balance)}. Add fewer, or top up first.')
    return DeltaCrownTransaction.objects.create(
        wallet=wallet, amount=amount, reason=reason, tournament_id=tournament.pk, registration_id=registration_id,
        note=note[:255], created_by=actor, cached_balance_after=wallet.cached_balance + amount,
        idempotency_key=f'prizefund_{tournament.pk}_{key}')


def _lock(tournament):
    """Coins of one event move one request at a time."""
    Tournament.objects.select_for_update().only('pk').get(pk=tournament.pk)


@transaction.atomic
def add_coins(tournament, actor, amount, *, from_platform=False) -> None:
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise PrizeError('Enter how many coins to add.')
    if not 0 < amount <= MAX_COINS:
        raise PrizeError(f'Enter a number from 1 to {MAX_COINS:,}.')
    if from_platform and not actor.is_superuser:
        raise PrizeError('Only an OwnLobby super admin can use the platform’s coins.')
    _lock(tournament)
    wallet = get_master_treasury() if from_platform else wallet_for(actor.profile)
    _move(wallet.pk, -amount, tournament, actor, reason=Reason.ESCROW_LOCK, key=f'in_{uuid4().hex[:16]}',
          note=f'Prize coins for {tournament.name}')
    if from_platform:
        from apps.economy.fortress_services import _write_audit
        _write_audit('AIRDROP', actor, note=f'Prize coins for {tournament.name}', amount=amount, target_label=tournament.slug)


@transaction.atomic
def return_coins(tournament, actor, keep: int) -> int:
    """Give back what is not needed for prizes, to the wallets it came from (newest first)."""
    _lock(tournament)
    back = left = max(0, coins_left(tournament) - keep)
    if not left:
        raise PrizeError('Every coin here is needed for the prizes. Lower the prizes first.')
    prefix = f'prizefund_{tournament.pk}_'
    sources = (_ledger(tournament)
               .filter(Q(idempotency_key__startswith=f'{prefix}in_') | Q(idempotency_key__startswith=f'{prefix}back_'))
               .values('wallet').annotate(net=Sum('amount'), last=Max('id')).order_by('-last'))
    for source in sources:
        give = min(left, -source['net'])
        if give > 0:
            _move(source['wallet'], give, tournament, actor, reason=Reason.ESCROW_REFUND, key=f'back_{uuid4().hex[:16]}',
                  note=f'Unused prize coins from {tournament.name}')
            left -= give
    return back


# ── Who is due what ───────────────────────────────────────────

def due(config, standings) -> dict:
    """{(placement, registration id): (coins, money, item)} for every decided place and award."""
    from apps.tournaments.services.prize_config_service import _ordinal
    holders = defaultdict(set)
    for row in standings:
        if row.get('registration_id'):
            holders[int(row['placement'])].add(int(row['registration_id']))
    out = {}
    for tier in config['placements']:
        people = holders.get(tier['rank'], ())
        if (tier['fiat'] or tier['coins']) and len(people) == 1:  # a shared place waits for the organizer
            out[_ordinal(tier['rank']), *people] = (tier['coins'], tier['fiat'], '')
    for award in config['special_awards']:
        item = award['reward_text'] or (award['title'] if award['type'] != 'cash' else '')
        if award['recipient_id'] and (award['fiat'] or award['coins'] or item):
            out[f'award:{award["id"]}', award['recipient_id']] = (award['coins'], award['fiat'], item)
    return out


def _was_sent(row) -> bool:
    """True once any part of the prize was handed over."""
    return bool(row.coin_transaction_id or row.status == row.Status.COMPLETED or _claim(row, 'paid'))


def _plan(tournament, wanted):
    """(rows to drop, rows to change, rows to make) so the prizes match the results. Nothing that was sent changes."""
    rows = list(PrizeTransaction.objects.filter(tournament=tournament)
                .exclude(placement=PrizeTransaction.Placement.PARTICIPATION).select_related('claim'))
    # One prize per place: after a result is corrected, a prize that was sent is not sent a second time.
    sent = {row.placement for row in rows if _was_sent(row)}
    wanted = {key: value for key, value in wanted.items() if key[0] not in sent}
    drop, change = [], []
    for row in rows:
        if _was_sent(row):
            continue
        value = wanted.pop((row.placement, row.participant_id), None)
        if value is None:
            if row.status != row.Status.FAILED:
                drop.append(row)
            continue
        fresh = {**dict(zip(('amount', 'fiat_amount', 'item'), value)), 'status': row.Status.PENDING}
        if any(getattr(row, field) != new for field, new in fresh.items()):
            change.append((row, fresh))
    return drop, change, wanted


def sync(tournament, config, standings) -> None:
    """Make the prize rows match the results."""
    from apps.tournaments.services.prize_config_service import PrizeConfigService
    if not PrizeConfigService.has_configured_placements(tournament):
        return  # the default split is only a suggestion until the organizer saves it
    wanted = due(config, standings)
    # An award can still name someone who left the event.
    here = set(Registration.objects.filter(tournament=tournament, is_deleted=False, pk__in=[pk for _, pk in wanted]).values_list('pk', flat=True))
    wanted = {key: value for key, value in wanted.items() if key[1] in here}
    if not any(_plan(tournament, wanted)):
        return
    with transaction.atomic():
        _lock(tournament)  # so a page view can never drop a prize that is being sent
        drop, change, make = _plan(tournament, wanted)
        for row in drop:
            if _claim(row):
                PrizeTransaction.objects.filter(pk=row.pk).update(status=row.Status.FAILED, notes='The result changed.')
            else:
                row.delete()
        for row, fresh in change:
            PrizeTransaction.objects.filter(pk=row.pk).update(**fresh)
        for (placement, participant_id), (coins, money, item) in make.items():
            PrizeTransaction.objects.create(tournament=tournament, participant_id=participant_id, placement=placement,
                                            amount=coins, fiat_amount=money, item=item)


def _claim(row, *states):
    claim = getattr(row, 'claim', None)
    return claim if claim and (not states or claim.status in states) else None


def state(row) -> dict:
    """What is still open for one prize, in the words both screens use."""
    done = row.status == row.Status.COMPLETED
    claim = _claim(row)
    details = (claim.claim_details or {}) if claim else {}
    by_hand = bool(row.fiat_amount or row.item)
    if not by_hand:
        hand = ''
    elif done or _claim(row, 'paid'):
        hand = 'sent'
    elif not claim:
        hand = 'waiting'
    else:
        hand = 'asked_again' if claim.status == 'rejected' else 'ready'
    return {
        'id': row.pk, 'placement': row.placement, 'coins': int(row.amount), 'fiat': float(row.fiat_amount), 'item': row.item,
        'coins_state': '' if not row.amount else 'sent' if row.coin_transaction_id or done else 'waiting',
        'hand_state': hand,
        'reason': details.get('asked_again', '') if hand == 'asked_again' else '',
        'reference': (details.get('payment_review') or {}).get('payment_reference', '') if hand == 'sent' else '',
        'received_at': details.get('received_at', ''),
    }


# ── People ────────────────────────────────────────────────────

def receivers(registrations) -> dict:
    """{registration id: user}. A player gets their own prize; a team's prize goes to its owner."""
    from apps.organizations.models import TeamMembership
    teams = {}
    for member in (TeamMembership.objects.filter(team_id__in={r.team_id for r in registrations if r.team_id}, status='ACTIVE')
                   .filter(Q(role__in=['OWNER', 'MANAGER']) | Q(is_tournament_captain=True)).select_related('user__profile')):
        rank = 0 if member.role == 'OWNER' else 1 if member.is_tournament_captain else 2
        if member.team_id not in teams or rank < teams[member.team_id][0]:
            teams[member.team_id] = (rank, member.user)
    return {r.pk: r.user if r.user_id else teams.get(r.team_id, (0, None))[1] for r in registrations}


def can_receive(user, registration) -> bool:
    """Who may say where the prize goes: the player, or the team's owner, manager or captain."""
    if registration.user_id:
        return registration.user_id == user.pk
    from apps.organizations.models import TeamMembership
    return (TeamMembership.objects.filter(team_id=registration.team_id, user=user, status='ACTIVE')
            .filter(Q(role__in=['OWNER', 'MANAGER']) | Q(is_tournament_captain=True)).exists())


def _tell(user, tournament, key, title, body):
    from apps.notifications.services import notify
    url = reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug}) + '?tab=prizes'
    transaction.on_commit(lambda: notify(
        [user], event='payout_received', title=title, body=body, url=url, tournament=tournament, category='tournaments',
        fingerprint=f'prize:{key}'))


# ── Handing over ──────────────────────────────────────────────

@transaction.atomic
def send_coins(tournament, actor) -> int:
    """Send every coin prize that is still open. Returns how many winners got theirs."""
    _lock(tournament)
    if not is_published(tournament):
        raise PrizeError('Publish the results first, so everyone sees who won.')
    rows = list(PrizeTransaction.objects.filter(
        tournament=tournament, status=PrizeTransaction.Status.PENDING, coin_transaction_id__isnull=True, amount__gt=0,
    ).exclude(placement='participation').select_related('participant__user__profile', 'claim'))
    people = receivers([row.participant for row in rows])
    rows = [row for row in rows if people[row.participant_id]]
    if not rows:
        raise PrizeError('There are no coin prizes to send.')
    short = sum(int(row.amount) for row in rows) - coins_left(tournament)
    if short > 0:
        raise PrizeError(f'Add {coins_text(short)} to this event first.')
    for row in rows:
        user = people[row.participant_id]
        title = prize_title(tournament, row.placement)
        entry = _move(wallet_for(user.profile).pk, int(row.amount), tournament, actor,
                      reason=REASONS.get(row.placement, Reason.PARTICIPATION), key=f'prize_{row.pk}',
                      note=f'{title}: {tournament.name}', registration_id=row.participant_id)
        fields = {'coin_transaction_id': entry.pk, 'processed_by': actor, 'updated_at': timezone.now()}
        if not (row.fiat_amount or row.item) or _claim(row, 'paid'):
            fields['status'] = row.Status.COMPLETED
        PrizeTransaction.objects.filter(pk=row.pk).update(**fields)
        _tell(user, tournament, f'{row.pk}:coins', f'You got {coins_text(row.amount)}', f'{title} in {tournament.name}. The coins are in your wallet.')
    return len(rows)


def is_published(tournament) -> bool:
    result = TournamentResult.objects.filter(tournament=tournament, is_deleted=False).first()
    return bool(result and result.final_standings)


def prize_title(tournament, placement) -> str:
    from apps.tournaments.services.prize_config_service import PrizeConfigService, _ordinal
    config = PrizeConfigService.get_config(tournament)
    if placement.startswith('award:'):
        return next((a['title'] for a in config['special_awards'] if f'award:{a["id"]}' == placement), 'Special award')
    return next((t['title'] for t in config['placements'] if _ordinal(t['rank']) == placement), placement)


def _row(tournament, row_id):
    _lock(tournament)
    row = (PrizeTransaction.objects.filter(tournament=tournament, pk=row_id)
           .select_related('participant__user', 'claim__claimed_by').first())
    if not row or row.status == row.Status.FAILED:
        raise PrizeError('This prize is not open any more. Reload the page.')
    return row


@transaction.atomic
def mark_sent(tournament, actor, row_id, reference='') -> None:
    """The organizer sent the money or the item, with or without the winner's form."""
    row = _row(tournament, row_id)
    if state(row)['hand_state'] in ('', 'sent'):
        raise PrizeError('There is nothing left to send for this prize.')
    user = receivers([row.participant])[row.participant_id]
    claim = _claim(row) or (user and PrizeClaim(prize_transaction=row, claimed_by=user, payout_method=PrizeClaim.PAYOUT_OTHER))
    if not claim:
        raise PrizeError('This team has no owner to send the prize to.')
    claim.status, claim.paid_at = claim.STATUS_PAID, timezone.now()
    claim.claim_details = {**(claim.claim_details or {}), 'payment_review': {
        'payment_reference': reference[:160], 'marked_paid_by_id': actor.pk, 'marked_paid_at': claim.paid_at.isoformat()}}
    claim.save()
    fields = {'processed_by': actor, 'updated_at': claim.paid_at}
    if not row.amount or row.coin_transaction_id:
        fields['status'] = row.Status.COMPLETED
    PrizeTransaction.objects.filter(pk=row.pk).update(**fields)
    _tell(claim.claimed_by, tournament, f'{row.pk}:sent', 'Your prize was sent',
          f'{prize_title(tournament, row.placement)} in {tournament.name}.' + (f' Reference: {reference[:160]}.' if reference else ''))


@transaction.atomic
def ask_again(tournament, row_id, reason) -> None:
    """The winner's number or address is wrong: they fill in the form again."""
    row = _row(tournament, row_id)
    claim = _claim(row, 'pending', 'processing')
    if not claim:
        raise PrizeError('There are no details to ask for again.')
    if not reason:
        raise PrizeError('Say what is wrong, so the winner can fix it.')
    claim.status = claim.STATUS_REJECTED
    claim.claim_details = {**(claim.claim_details or {}), 'asked_again': reason[:300]}
    claim.save(update_fields=['status', 'claim_details', 'updated_at'])
    _tell(claim.claimed_by, tournament, f'{row.pk}:again:{claim.updated_at.isoformat()}', 'Check your prize details',
          f'{tournament.name}: {reason[:300]}')


def tell_winners(tournament) -> None:
    """After publishing: ask winners of money or items how they want to receive it."""
    rows = [row for row in PrizeTransaction.objects.filter(tournament=tournament, status=PrizeTransaction.Status.PENDING)
            .select_related('participant__user', 'claim') if state(row)['hand_state'] == 'waiting']
    people = receivers([row.participant for row in rows])
    for row in rows:
        if people[row.participant_id]:
            _tell(people[row.participant_id], tournament, f'{row.pk}:won', 'You won a prize',
                  f'{prize_title(tournament, row.placement)} in {tournament.name}. Say how you want to receive it.')


METHODS = {'bkash': 'bKash', 'nagad': 'Nagad', 'rocket': 'Rocket', 'bank': 'Bank transfer', 'other': 'Something else'}


@transaction.atomic
def give_details(tournament, user, registration, row_id, data) -> PrizeClaim:
    """The winner says where the money or the item should go. They can change it until the prize is sent."""
    row = _row(tournament, row_id)
    if row.participant_id != registration.pk or not can_receive(user, registration):
        raise PrizeError('Only the winner can do this. For a team, that is the owner, a manager or the captain.')
    if state(row)['hand_state'] in ('', 'sent'):
        raise PrizeError('There is nothing to fill in for this prize.')

    def text(source, key, limit=120):
        return str(source.get(key) or '').strip()[:limit]

    courier = data.get('courier') if isinstance(data.get('courier'), dict) else {}
    courier = {key: text(courier, key, 500 if key in ('address', 'notes') else 120)
               for key in ('full_name', 'phone', 'address', 'district', 'notes')}
    method, number, name, note = text(data, 'method', 20), text(data, 'number', 80), text(data, 'name'), text(data, 'note', 500)
    if row.fiat_amount:
        if method not in METHODS:
            raise PrizeError('Choose how you want to get the money.')
        if method == 'other' and not (number or note):
            raise PrizeError('Say how the organizer can send you the money.')
        if method != 'other' and not number:
            raise PrizeError('Enter your account number.' if method == 'bank' else f'Enter your {METHODS[method]} number.')
        if method == 'bank' and not (name and note):
            raise PrizeError('Enter the account name, and the bank and branch.')
    elif not (note or courier['address']):
        raise PrizeError('Tell the organizer how to get the prize to you.')
    if courier['address'] and not (courier['full_name'] and courier['phone']):
        raise PrizeError('Add a name and a phone number for the delivery.')
    method = method if method in METHODS else 'other'
    claim, _ = PrizeClaim.objects.update_or_create(prize_transaction=row, defaults={
        'claimed_by': user, 'payout_method': method, 'status': PrizeClaim.STATUS_PENDING,
        'payout_destination': f'{METHODS[method]} ending {number[-4:]}'[:100] if number else METHODS[method],
        'claim_details': {
            'payout': {'method': method, 'method_label': METHODS[method], 'payout_number': number, 'account_name': name, 'note': note},
            'courier': courier}})
    return claim


@transaction.atomic
def confirm_received(tournament, user, registration, row_id) -> None:
    row = _row(tournament, row_id)
    claim = _claim(row, 'paid')
    if row.participant_id != registration.pk or not claim or not can_receive(user, registration):
        raise PrizeError('Only the winner can confirm a prize that was sent.')
    claim.claim_details = {**(claim.claim_details or {}), 'received_at': timezone.now().isoformat()}
    claim.save(update_fields=['claim_details', 'updated_at'])


# ── What both screens show ────────────────────────────────────

def saved_numbers(user) -> dict:
    """Numbers the winner already saved in their wallet, so the form starts filled in."""
    wallet = DeltaCrownWallet.objects.filter(profile__user=user).first()
    if not wallet:
        return {}
    return {'bkash': wallet.bkash_number, 'nagad': wallet.nagad_number, 'rocket': wallet.rocket_number,
            'bank': wallet.bank_account_number, 'bank_name': wallet.bank_account_name,
            'bank_note': ', '.join(filter(None, [wallet.bank_name, wallet.bank_branch]))}


def fund_summary(tournament, user, rows) -> dict:
    """The event's coins for the organizer: what is here, what the open prizes need, what is missing."""
    left = int(coins_left(tournament))
    need = sum(int(row.amount) for row in rows if row.status == row.Status.PENDING and not row.coin_transaction_id
               and row.placement != row.Placement.PARTICIPATION)
    wallet = DeltaCrownWallet.objects.filter(profile__user=user).first()
    return {'left': left, 'need': need, 'missing': max(0, need - left), 'my_coins': int(wallet.cached_balance) if wallet else 0,
            'can_use_platform': user.is_superuser}


AWARD_BOARDS = ((r'boot|scorer|most goals', 'goals'), (r'glove|clean sheet', 'clean_sheets'), (r'fair play', 'fair_play'))


def suggested_winners(tournament, awards) -> dict:
    """{award id: {registration_id, name, why}} for awards the match numbers can decide. Shared first places are left out."""
    from apps.tournaments.services import tournament_stats
    open_awards = [award for award in awards if not (award['recipient_id'] or award['recipient_name'])]
    boards, out = None, {}
    for award in open_awards:
        title = award['title'].lower()
        best = None
        if re.search(r'eliminat|kills', title):
            top = list(GroupStanding.objects.filter(group__tournament=tournament, is_deleted=False, total_kills__gt=0)
                       .order_by('-total_kills')[:2])
            if top and (len(top) == 1 or top[0].total_kills > top[1].total_kills):
                best = (top[0].team_id or top[0].user_id, f'{top[0].total_kills} eliminations')
        elif key := next((board for pattern, board in AWARD_BOARDS if re.search(pattern, title)), None):
            if boards is None:
                model = tournament_stats.build(tournament, boards_filter=False) or {}
                boards = {b['key']: b for b in [model.get('featured'), *model.get('boards', [])] if b}
            leaders = [row for row in boards.get(key, {}).get('rows', []) if row['rank'] == 1]
            if len(leaders) == 1:
                best = (leaders[0]['id'], ' '.join(filter(None, [leaders[0]['display'], boards[key]['unit']])))
        registration = best and Registration.objects.filter(
            Q(user_id=best[0], team_id__isnull=True) | Q(team_id=best[0]), tournament=tournament, is_deleted=False).first()
        if registration:
            out[award['id']] = {'registration_id': registration.pk, 'why': best[1]}
    if out:
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        names = ParticipantIdentityService.for_registrations(tournament, [row['registration_id'] for row in out.values()])
        for row in out.values():
            row['name'] = (names.get(row['registration_id']) or {}).get('name') or ''
    return out
