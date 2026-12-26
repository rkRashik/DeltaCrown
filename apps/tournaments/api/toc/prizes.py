"""
TOC API - Prize Tab views.

Backs the modern Prizes & Awards tab:

  GET  /api/toc/<slug>/prizes/
  POST /api/toc/<slug>/prizes/save/
  POST /api/toc/<slug>/prizes/publish/
  POST /api/toc/<slug>/prizes/fund/, fund/return/, send/ and <prize_id>/
"""

from __future__ import annotations

import logging

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.cache_utils import bump_toc_scopes
from apps.tournaments.models import Registration, TournamentResult
from apps.organizations.models import Team
from apps.tournaments.services import prize_delivery
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.completion_truth import ensure_post_finalization
from apps.tournaments.services.participant_identity import ParticipantIdentityService
from apps.tournaments.services.placement_service import PlacementService
from apps.tournaments.services.prize_config_service import PrizeConfigService
from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel
from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker

logger = logging.getLogger(__name__)


def _has_any(tournament, user, codes):
    return StaffPermissionChecker(tournament, user).has_any(codes)


def _invalidate_rewards_cache(tournament):
    cache.delete(f'public_prize_overview_v1_{tournament.id}')
    cache.delete(f'public_prize_overview_v2_{tournament.id}')


def _registration_label(registration):
    team = getattr(registration, '_resolved_team', None) or getattr(registration, 'team', None)
    if team and getattr(team, 'name', None):
        return str(team.name)
    user = getattr(registration, 'user', None)
    if user:
        return getattr(user, 'username', '') or f'User #{user.pk}'
    return f'Registration #{registration.pk}'


def _registration_subtitle(registration):
    parts = []
    if getattr(registration, 'status', None):
        parts.append(str(registration.status).replace('_', ' ').title())
    team = getattr(registration, '_resolved_team', None) or getattr(registration, 'team', None)
    if team and getattr(team, 'tag', None):
        parts.append(str(team.tag))
    return ', '.join(parts)


class PrizeConfigView(TOCBaseView):
    """GET /api/toc/<slug>/prizes/ - config, public preview, operations."""

    def get(self, request, slug):
        payload = TournamentRewardsReadModel.toc_payload(
            self.tournament,
            user=request.user,
        )
        response = Response(payload)
        if payload.get('operations', {}).get('status', {}).get('completed'):
            _invalidate_rewards_cache(self.tournament)
            response['Cache-Control'] = 'no-store, max-age=0'
        return response


class PrizeConfigSaveView(TOCBaseView):
    """POST /api/toc/<slug>/prizes/save/ - persist prize configuration."""

    def post(self, request, slug):
        if not _has_any(self.tournament, request.user, ['full_access', 'edit_settings']):
            return Response(
                {'error': 'You do not have permission to edit prize settings.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            saved = PrizeConfigService.save_config(
                self.tournament,
                request.data or {},
                actor=request.user,
            )
        except ValidationError as e:
            return Response({'error': ' '.join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
        except (TypeError, ValueError) as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        bump_toc_scopes(self.tournament.id, 'overview', 'analytics', 'prizes')
        _invalidate_rewards_cache(self.tournament)
        payload = TournamentRewardsReadModel.toc_payload(
            self.tournament,
            user=request.user,
        )
        payload.update({'config': saved, 'status': 'saved'})
        return Response(payload)


class PrizePublishView(TOCBaseView):
    """
    POST /api/toc/<slug>/prizes/publish/

    Re-derive placements and persist them onto TournamentResult. Idempotent.
    """

    def post(self, request, slug):
        if not _has_any(
            self.tournament,
            request.user,
            ['full_access', 'edit_settings', 'manage_brackets'],
        ):
            return Response(
                {'error': 'You do not have permission to publish placements.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            PlacementService.persist_standings(self.tournament, actor=request.user)
        except ValidationError as e:
            return Response({'error': ' '.join(e.messages), 'status': 'failed'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.exception('Prize publish failed for %s', slug)
            return Response(
                {'error': str(e), 'status': 'failed'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ensure_post_finalization(self.tournament, actor=request.user)  # published places end the event everywhere
        bump_toc_scopes(self.tournament.id, 'overview', 'analytics', 'standings', 'prizes')
        _invalidate_rewards_cache(self.tournament)
        payload = TournamentRewardsReadModel.toc_payload(
            self.tournament,
            user=request.user,
        )
        prize_delivery.tell_winners(self.tournament)
        payload['status'] = 'published'
        return Response(payload)


class _PrizeDeliveryView(TOCBaseView):
    """Changes for staff who handle payments. Each answers with the fresh prize screen, or a plain sentence."""

    required_capabilities = ('approve_payments',)

    def post(self, request, slug, **kwargs):
        try:
            self.act(request, request.data or {}, **kwargs)
        except prize_delivery.PrizeError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        bump_toc_scopes(self.tournament.id, 'overview', 'analytics', 'standings', 'prizes')
        _invalidate_rewards_cache(self.tournament)
        return Response(TournamentRewardsReadModel.toc_payload(self.tournament, user=request.user))


class PrizeFundView(_PrizeDeliveryView):
    """POST prizes/fund/ {amount, from_platform}: put coins into the event."""

    def act(self, request, data):
        prize_delivery.add_coins(self.tournament, request.user, data.get('amount'), from_platform=data.get('from_platform') is True)


class PrizeFundReturnView(_PrizeDeliveryView):
    """POST prizes/fund/return/: coins no prize needs go back to the wallets they came from."""

    def act(self, request, data):
        fund = TournamentRewardsReadModel.toc_payload(self.tournament, user=request.user)['operations']['fund']
        prize_delivery.return_coins(self.tournament, request.user, fund['need'])


class PrizeSendView(_PrizeDeliveryView):
    """POST prizes/send/: every coin prize that is still open goes to its winner's wallet."""

    def act(self, request, data):
        prize_delivery.send_coins(self.tournament, request.user)


class PrizeRowView(_PrizeDeliveryView):
    """POST prizes/<id>/ {action: sent | ask_again}: money and items the organizer sends themselves."""

    def act(self, request, data, prize_id):
        if data.get('action') == 'sent':
            prize_delivery.mark_sent(self.tournament, request.user, prize_id, str(data.get('reference') or '').strip())
        elif data.get('action') == 'ask_again':
            prize_delivery.ask_again(self.tournament, prize_id, str(data.get('reason') or '').strip())
        else:
            raise prize_delivery.PrizeError('Choose what to do with this prize.')


class PrizeRecipientSearchView(TOCBaseView):
    """GET /api/toc/<slug>/prizes/recipients/?q= - participant picker."""

    def get(self, request, slug):
        query = str(request.GET.get('q') or '').strip()
        qs = (
            Registration.objects
            .filter(tournament=self.tournament, is_deleted=False)
            .select_related('user', 'user__profile')
            .order_by('id')
        )
        registrations = list(qs[:200])
        team_ids = [reg.team_id for reg in registrations if getattr(reg, 'team_id', None)]
        teams = {
            team.id: team
            for team in Team.objects.filter(id__in=team_ids)
        }
        for reg in registrations:
            reg._resolved_team = teams.get(reg.team_id)
        identities = ParticipantIdentityService.for_registrations(
            self.tournament,
            [reg.id for reg in registrations],
        )
        if query:
            needle = query.casefold()
            registrations = [
                reg for reg in registrations
                if needle in ((identities.get(reg.id) or {}).get('name') or _registration_label(reg) or '').casefold()
                or needle in (_registration_subtitle(reg) or '').casefold()
            ]
        results = []
        for reg in registrations[:30]:
            identity = identities.get(reg.id) or {}
            image_url = identity.get('image_url') or identity.get('logo_url') or identity.get('avatar_url') or ''
            results.append({
                'registration_id': reg.id,
                'name': identity.get('name') or _registration_label(reg),
                'subtitle': _registration_subtitle(reg),
                'image_url': image_url,
                'logo_url': identity.get('logo_url') or image_url,
                'avatar_url': identity.get('avatar_url') or image_url,
                'status': reg.status,
                'team_id': getattr(reg, 'team_id', None),
                'user_id': getattr(reg, 'user_id', None),
            })
        return Response({'results': results})


class PrizePlacementAssignView(TOCBaseView):
    """POST /api/toc/<slug>/prizes/placements/assign/ - manual placement override."""

    def post(self, request, slug):
        if not _has_any(
            self.tournament,
            request.user,
            ['full_access', 'edit_settings', 'manage_brackets'],
        ):
            return Response(
                {'error': 'You do not have permission to assign placements.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            rank = int(request.data.get('rank') or 0)
            recipient_id = int(request.data.get('recipient_id') or 0)
        except (TypeError, ValueError):
            return Response({'error': 'Choose a place and a player from the list.'}, status=status.HTTP_400_BAD_REQUEST)
        if rank not in {1, 2, 3, 4}:
            return Response({'error': 'Rank must be 1, 2, 3, or 4.'}, status=status.HTTP_400_BAD_REQUEST)
        recipient = (
            Registration.objects
            .filter(tournament=self.tournament, is_deleted=False, id=recipient_id)
            .select_related('user')
            .first()
        )
        if not recipient:
            return Response({'error': 'Recipient is not registered in this tournament.'}, status=status.HTTP_400_BAD_REQUEST)
        if getattr(recipient, 'team_id', None):
            recipient._resolved_team = Team.objects.filter(id=recipient.team_id).first()
        recipient_identity = ParticipantIdentityService.for_registrations(
            self.tournament,
            {recipient.id},
        ).get(int(recipient.id), {})
        recipient_name = recipient_identity.get('name') or _registration_label(recipient)

        payload = PlacementService.standings_payload(self.tournament)
        standings = list(payload.get('standings') or [])
        standings = [row for row in standings if int(row.get('placement') or 0) != rank]
        standings.append({
            'placement': rank,
            'registration_id': recipient.id,
            'team_name': recipient_name,
            'source': 'manual_assignment',
            'is_tied': False,
            'tied_with': [],
        })
        standings.sort(key=lambda row: int(row.get('placement') or 0))

        winner_id = next((r.get('registration_id') for r in standings if int(r.get('placement') or 0) == 1), None)
        if not winner_id:
            return Response(
                {'error': 'Champion must exist before manual placement assignment.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result, _ = TournamentResult.objects.get_or_create(
            tournament=self.tournament,
            defaults={
                'winner_id': winner_id,
                'determination_method': 'manual',
                'created_by': request.user,
                'rules_applied': {
                    'source': 'manual_prize_assignment',
                    'assigned_rank': rank,
                },
            },
        )
        field_by_rank = {
            1: 'winner_id',
            2: 'runner_up_id',
            3: 'third_place_id',
            4: 'fourth_place_id',
        }
        setattr(result, field_by_rank[rank], recipient.id)
        for required_rank, field_name in ((1, 'winner_id'), (2, 'runner_up_id')):
            if not getattr(result, field_name):
                value = next((
                    row.get('registration_id')
                    for row in standings
                    if int(row.get('placement') or 0) == required_rank
                ), None)
                if value:
                    setattr(result, field_name, value)
        result.final_standings = standings
        result.determination_method = 'manual'
        rules = dict(result.rules_applied or {})
        rules.setdefault('manual_assignments', [])
        rules['manual_assignments'].append({
            'rank': rank,
            'registration_id': recipient.id,
            'recipient_name': recipient_name,
            'assigned_by_id': getattr(request.user, 'id', None),
            'assigned_at': timezone.now().isoformat(),
        })
        result.rules_applied = rules
        result.is_override = True
        result.save(update_fields=[
            'winner_id',
            'runner_up_id',
            'third_place_id',
            'fourth_place_id',
            'final_standings',
            'determination_method',
            'rules_applied',
            'is_override',
            'updated_at',
        ])

        bump_toc_scopes(self.tournament.id, 'overview', 'analytics', 'standings', 'prizes')
        _invalidate_rewards_cache(self.tournament)
        payload = TournamentRewardsReadModel.toc_payload(
            self.tournament,
            user=request.user,
        )
        payload['status'] = 'placement_assigned'
        return Response(payload)


class PrizeBronzeCreateView(TOCBaseView):
    """POST /api/toc/<slug>/prizes/bronze/create/ - organizer repair shortcut."""

    def post(self, request, slug):
        if not _has_any(
            self.tournament,
            request.user,
            ['full_access', 'edit_settings', 'manage_brackets'],
        ):
            return Response(
                {'error': 'You do not have permission to create a Third Place Match.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            match = BracketService.create_bronze_match_from_semifinal_losers(
                self.tournament.id,
                actor=request.user,
            )
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        bump_toc_scopes(self.tournament.id, 'brackets', 'matches', 'overview', 'analytics', 'standings', 'prizes')
        _invalidate_rewards_cache(self.tournament)
        payload = TournamentRewardsReadModel.toc_payload(
            self.tournament,
            user=request.user,
        )
        payload['status'] = 'bronze_created'
        payload['bronze_match'] = {
            'id': match.id,
            'participant1_name': match.participant1_name,
            'participant2_name': match.participant2_name,
            'state': match.state,
        }
        return Response(payload, status=status.HTTP_201_CREATED)
