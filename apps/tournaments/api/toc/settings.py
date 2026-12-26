"""
TOC API Views — Sprint 10G: Settings & Configuration (1:1 Database Parity).

S8-B1 GET/PUT  settings/               — Tournament settings CRUD
S8-B2 GET/PUT  settings/game-config/   — Game match config
S8-B3 GET/POST settings/map-pool/      — Map pool list / add
S8-B3 PUT/PATCH/DEL settings/map-pool/<id>/ — Map update / delete
S8-B3 POST     settings/map-pool/reorder/ — Reorder maps
S8-B4 GET/POST settings/veto/<match_id>/ — Veto session read/create
S8-B4 POST     settings/veto/<match_id>/advance/ — Advance veto step
S8-B5 GET/POST settings/regions/       — Server region list / save
S8-B5 DELETE   settings/regions/<id>/  — Delete region
S8-B6 GET/POST settings/rulebook/      — Rulebook version list / create
S8-B6 PUT      settings/rulebook/<id>/ — Update version
S8-B6 POST     settings/rulebook/<id>/publish/ — Publish version
S8-B7 GET/PUT  settings/br-scoring/    — BR scoring matrix
S10G  GET/POST settings/payment-methods/ — Payment method list / add
S10G  DELETE   settings/payment-methods/<id>/ — Delete payment method
S10G  POST     settings/upload/        — File upload (banner, thumbnail, pdfs)
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models import Tournament, Match
from apps.tournaments.models.game_config import MapPoolEntry, ServerRegion, RulebookVersion
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker


# ------------------------------------------------------------------
# S8-B1: Tournament Settings
# ------------------------------------------------------------------

def _require_event_map(tournament, map_id):
    raw = str(map_id)
    if raw.startswith('game:'):
        from apps.games.models.map_pool import GameMapPool
        get_object_or_404(GameMapPool, pk=raw.split(':', 1)[1], game=tournament.game)
    else:
        get_object_or_404(MapPoolEntry, pk=raw, config__tournament=tournament)


class TOCConfigurationView(TOCBaseView):
    """Configuration requires an explicit tournament editing capability."""

    resource_model = None
    resource_tournament_field = 'tournament'
    staff_can_read = False

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.staff_can_read and request.method == 'GET':
            return
        checker = StaffPermissionChecker(self.tournament, request.user)
        if not (checker.can_edit_settings() or checker.has_permission('full_access')):
            raise PermissionDenied('You do not have permission to configure this tournament.')
        if self.resource_model is not None:
            get_object_or_404(self.resource_model, pk=kwargs['pk'], **{self.resource_tournament_field: self.tournament})



class SettingsView(TOCConfigurationView):
    """GET tournament settings / PUT to update."""

    def get(self, request, slug):
        data = TOCSettingsService.get_settings(self.tournament)
        return Response(data)

    def put(self, request, slug):
        data = request.data
        if not request.user.is_staff:  # the official badge and the home page are OwnLobby's to give
            data = {key: value for key, value in data.items() if key not in {"is_official", "is_featured"}}
        result = TOCSettingsService.update_settings(
            self.tournament,
            data,
            expected_settings_version=request.data.get("settings_version"),
        )
        if isinstance(result, dict) and isinstance(result.get("error"), dict):
            if result["error"].get("type") == "validation":
                return Response(result, status=status.HTTP_400_BAD_REQUEST)
            if result["error"].get("type") == "conflict":
                return Response(result, status=status.HTTP_409_CONFLICT)
        return Response(result)


class FormConfigurationView(TOCConfigurationView):
    """GET / PUT registration form configuration for this tournament."""

    def get(self, request, slug):
        data = TOCSettingsService.get_form_configuration(self.tournament)
        return Response(data)

    def put(self, request, slug):
        result = TOCSettingsService.update_form_configuration(self.tournament, request.data)
        if "error" in result:
            return Response(result, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


# ------------------------------------------------------------------
# S8-B2: Game Match Config
# ------------------------------------------------------------------

class GameConfigView(TOCConfigurationView):
    """GET game config / PUT to save."""

    def get(self, request, slug):
        data = TOCSettingsService.get_game_config(self.tournament)
        return Response(data or {})

    def put(self, request, slug):
        result = TOCSettingsService.save_game_config(self.tournament, request.data)
        return Response(result)

    def post(self, request, slug):
        # Backward compatibility for callers that still POST updates.
        result = TOCSettingsService.save_game_config(self.tournament, request.data)
        return Response(result)


# ------------------------------------------------------------------
# S8-B3: Map Pool Management
# ------------------------------------------------------------------

class MapPoolListView(TOCConfigurationView):
    """GET map pool / POST to add map."""

    staff_can_read = True  # referees pick the map when they record a game

    def get(self, request, slug):
        data = TOCSettingsService.get_map_pool(self.tournament)
        return Response(data)

    def post(self, request, slug):
        result = TOCSettingsService.add_map(self.tournament, request.data)
        return Response(result, status=status.HTTP_201_CREATED)


class MapPoolDetailView(TOCConfigurationView):
    """PUT/PATCH to update map / DELETE to remove.

    PATCH ``{"is_active": bool}`` on a synthetic ``game:<pk>`` id will
    lazily materialise a ``MapPoolEntry`` mirroring the game default with
    the toggled flag. DELETE on a synthetic id is rejected (game-level
    maps are managed in the games admin).
    """

    def put(self, request, slug, pk):
        _require_event_map(self.tournament, pk)
        try:
            result = TOCSettingsService.update_map(str(pk), request.data, tournament=self.tournament)
            return Response(result)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, slug, pk):
        _require_event_map(self.tournament, pk)
        try:
            result = TOCSettingsService.update_map(str(pk), request.data, tournament=self.tournament)
            return Response(result)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, slug, pk):
        _require_event_map(self.tournament, pk)
        try:
            result = TOCSettingsService.delete_map(str(pk))
            return Response(result)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class MapPoolReorderView(TOCConfigurationView):
    """POST to reorder map pool."""

    def post(self, request, slug):
        ordered_ids = request.data.get("ordered_ids", [])
        result = TOCSettingsService.reorder_maps(self.tournament, ordered_ids)
        return Response(result)


class MapPoolToggleView(TOCConfigurationView):
    """POST {"map_id": str, "is_active": bool} — toggle a tournament's
    map availability. Handles synthetic ``game:<pk>`` ids by lazily
    materialising a ``MapPoolEntry`` mirroring the game default.

    Lives at a dedicated route (no path-param colon gymnastics) so the
    request can't be ambiguously decoded by URL converters / middleware.
    """

    def post(self, request, slug):
        body = request.data if isinstance(request.data, dict) else {}
        map_id = str(body.get("map_id") or "").strip()
        if not map_id:
            return Response({"error": "map_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        is_active_raw = body.get("is_active")
        if is_active_raw is None:
            return Response({"error": "is_active is required."}, status=status.HTTP_400_BAD_REQUEST)
        is_active = bool(is_active_raw)
        _require_event_map(self.tournament, map_id)
        try:
            result = TOCSettingsService.toggle_map(self.tournament, map_id, is_active)
            return Response(result)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


# ------------------------------------------------------------------
# S8-B4: Veto Sessions
# ------------------------------------------------------------------

class TOCMatchOperationView(TOCBaseView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        get_object_or_404(Match, pk=kwargs['match_pk'], tournament=self.tournament)
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            checker = StaffPermissionChecker(self.tournament, request.user)
            if not checker.has_any(['manage_brackets', 'edit_settings', 'full_access']):
                raise PermissionDenied('You do not have permission to manage this match.')


class VetoSessionView(TOCMatchOperationView):
    """GET veto session for match / POST to create."""

    def get(self, request, slug, match_pk):
        data = TOCSettingsService.get_veto_session(str(match_pk))
        return Response(data or {})

    def post(self, request, slug, match_pk):
        result = TOCSettingsService.create_veto_session(str(match_pk), request.data)
        return Response(result, status=status.HTTP_201_CREATED)


class VetoAdvanceView(TOCMatchOperationView):
    """POST to advance a veto step."""

    def post(self, request, slug, match_pk):
        result = TOCSettingsService.advance_veto(str(match_pk), request.data)
        if "error" in result:
            return Response(result, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


# ------------------------------------------------------------------
# S8-B5: Server Regions
# ------------------------------------------------------------------

class RegionListView(TOCConfigurationView):
    """GET regions / POST to create/update."""

    def get(self, request, slug):
        data = TOCSettingsService.get_regions(self.tournament)
        return Response(data)

    def post(self, request, slug):
        result = TOCSettingsService.save_region(self.tournament, request.data)
        return Response(result, status=status.HTTP_201_CREATED)


class RegionDeleteView(TOCConfigurationView):
    resource_model = ServerRegion

    """DELETE a region."""

    def delete(self, request, slug, pk):
        result = TOCSettingsService.delete_region(str(pk))
        return Response(result)


# ------------------------------------------------------------------
# S8-B6: Rulebook Versions
# ------------------------------------------------------------------

class RulebookListView(TOCConfigurationView):
    """GET all versions / POST to create new version."""

    def get(self, request, slug):
        data = TOCSettingsService.get_rulebook_versions(self.tournament)
        return Response(data)

    def post(self, request, slug):
        version = serializers.CharField(max_length=30).run_validation(
            request.data.get("version", serializers.empty),
        )
        if RulebookVersion.objects.filter(tournament=self.tournament, version=version).exists():
            return Response({"detail": "This version name is already in use."}, status=status.HTTP_400_BAD_REQUEST)
        data = {**request.data, "version": version}
        try:
            with transaction.atomic():
                result = TOCSettingsService.create_rulebook_version(self.tournament, data, user=request.user)
        except IntegrityError:
            return Response({"detail": "This version name is already in use."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result, status=status.HTTP_201_CREATED)


class RulebookDetailView(TOCConfigurationView):
    resource_model = RulebookVersion

    """PUT to update a version."""

    def put(self, request, slug, pk):
        result = TOCSettingsService.update_rulebook_version(str(pk), request.data)
        return Response(result)


class RulebookPublishView(TOCConfigurationView):
    resource_model = RulebookVersion

    """POST to publish a specific version."""

    def post(self, request, slug, pk):
        result = TOCSettingsService.publish_rulebook(str(pk))
        return Response(result)


# ------------------------------------------------------------------
# S8-B7: BR Scoring Matrix
# ------------------------------------------------------------------

class BRScoringView(TOCConfigurationView):
    """GET / PUT BR scoring matrix."""

    def get(self, request, slug):
        data = TOCSettingsService.get_br_scoring(self.tournament)
        return Response(data or {})

    def put(self, request, slug):
        result = TOCSettingsService.save_br_scoring(self.tournament, request.data)
        return Response(result)


# ------------------------------------------------------------------
# S10G: Payment Methods (TournamentPaymentMethod CRUD)
# ------------------------------------------------------------------

class PaymentSettingsView(TOCBaseView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        checker = StaffPermissionChecker(self.tournament, request.user)
        can_review = request.method == 'GET' and checker.has_permission('approve_payments')
        if not (checker.can_edit_settings() or checker.has_permission('full_access') or can_review):
            raise PermissionDenied('Payment settings are available to authorized tournament staff.')


class PaymentVerificationNoteView(PaymentSettingsView):
    def get(self, request, slug):
        config = self.tournament.config
        return Response({'note': config.get('payment_verification_note', '') if isinstance(config, dict) else ''})

    @transaction.atomic
    def put(self, request, slug):
        field = serializers.CharField(max_length=1000, allow_blank=True)
        note = field.run_validation(request.data.get('note', serializers.empty))
        tournament = Tournament.objects.select_for_update().get(pk=self.tournament.pk)
        config = dict(tournament.config) if isinstance(tournament.config, dict) else {}
        if note:
            config['payment_verification_note'] = note
        else:
            config.pop('payment_verification_note', None)
        tournament.config = config
        tournament.save(update_fields=['config', 'updated_at'])
        return Response({'note': note})


class PaymentMethodListView(PaymentSettingsView):
    """GET all payment methods / POST to add a new one."""

    def get(self, request, slug):
        data = TOCSettingsService.get_payment_methods(self.tournament)
        return Response(data)

    def post(self, request, slug):
        try:
            result = TOCSettingsService.add_payment_method(self.tournament, request.data)
        except DjangoValidationError as exc:
            return Response({'error': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        except IntegrityError:
            return Response({'error': 'This provider is already configured.'}, status=status.HTTP_409_CONFLICT)
        return Response(result, status=status.HTTP_201_CREATED)


class PaymentMethodDetailView(PaymentSettingsView):
    """PUT to update / DELETE to remove a payment method."""

    def put(self, request, slug, pk):
        try:
            result = TOCSettingsService.update_payment_method(self.tournament, int(pk), request.data)
        except DjangoValidationError as exc:
            return Response({'error': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        if "error" in result:
            return Response(result, status=status.HTTP_404_NOT_FOUND)
        return Response(result)

    def delete(self, request, slug, pk):
        result = TOCSettingsService.delete_payment_method(self.tournament, int(pk))
        return Response(result, status=status.HTTP_200_OK if result['deleted'] else status.HTTP_404_NOT_FOUND)


# ------------------------------------------------------------------
# S10G: File Upload (banner, thumbnail, rules_pdf, terms_pdf)
# ------------------------------------------------------------------

class SettingsFileUploadView(TOCConfigurationView):
    """POST multipart file upload for tournament image/file fields."""
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, slug):
        field_name = request.data.get("field")
        uploaded_file = request.FILES.get("file")
        if not field_name or not uploaded_file:
            return Response(
                {"error": "Both 'field' and 'file' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = TOCSettingsService.upload_file(self.tournament, field_name, uploaded_file)
        if "error" in result:
            return Response(result, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)

    def delete(self, request, slug):
        """Remove a rules or terms PDF, so players read the text again."""
        field_name = request.query_params.get("field")
        if field_name not in {"rules_pdf", "terms_pdf"}:
            return Response({"error": "Only a rules or terms PDF can be removed."}, status=status.HTTP_400_BAD_REQUEST)
        getattr(self.tournament, field_name).delete(save=False)
        self.tournament.save(update_fields=[field_name, "updated_at"])
        return Response({"field": field_name})


# ── S28: Tournament Cloning ───────────────────────────────────────

class CloneTournamentView(TOCConfigurationView):
    """
    POST /api/toc/<slug>/settings/clone/
    Deep-clone tournament (all settings, format config, scoring, map pool, etc.).
    Returns new tournament slug for immediate redirect.

    Body (optional):
        name  — override name for the clone (default: "<name> (Copy)")
    """

    def post(self, request, slug):
        from apps.tournaments.services.tournament_cloning_service import TournamentCloningService

        overrides = {}
        if "name" in request.data:
            overrides["name"] = request.data["name"]

        try:
            clone = TournamentCloningService.clone(
                source=self.tournament,
                organizer=request.user,
                overrides=overrides,
            )
        except Exception as exc:
            return Response(
                {"error": f"Clone failed: {exc}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({
            "slug": clone.slug,
            "name": clone.name,
            "id": clone.id,
            "message": f'Tournament cloned as "{clone.name}"',
        }, status=status.HTTP_201_CREATED)


# ── S28: Webhook Configuration ────────────────────────────────────

class WebhookConfigView(TOCConfigurationView):
    """
    GET/POST /api/toc/<slug>/settings/webhooks/
    Manage outgoing webhooks for external integrations.
    """

    def get(self, request, slug):
        config = self.tournament.config or {}
        webhooks = config.get('webhooks', [])
        return Response({'webhooks': webhooks})

    def post(self, request, slug):
        config = self.tournament.config or {}
        webhooks = request.data.get('webhooks', [])

        # Validate
        valid = []
        for wh in webhooks:
            if isinstance(wh, dict) and wh.get('url'):
                valid.append({
                    'url': wh['url'],
                    'events': wh.get('events', ['all']),
                    'enabled': wh.get('enabled', True),
                    'secret': wh.get('secret', ''),
                    'name': wh.get('name', 'Webhook'),
                })

        config['webhooks'] = valid
        self.tournament.config = config
        self.tournament.save(update_fields=['config'])
        return Response({'webhooks': valid, 'message': 'Webhooks updated'})


# ── S28: Danger Zone ──────────────────────────────────────────────

class DangerZoneDeleteView(TOCConfigurationView):
    """
    POST /api/toc/<slug>/settings/danger/delete/
    Permanently delete tournament (requires confirmation token).
    """

    def post(self, request, slug):
        if not (request.user.is_superuser or request.user == self.tournament.organizer):
            raise PermissionDenied('Only the organizer can delete an event.')
        confirm = request.data.get('confirm_slug', '')
        if confirm != self.tournament.slug:
            return Response(
                {'error': f'Type "{self.tournament.slug}" to confirm deletion'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        name = self.tournament.name
        self.tournament.delete()
        return Response({'message': f'Tournament "{name}" permanently deleted'})


class DangerZoneArchiveView(TOCConfigurationView):
    """
    POST /api/toc/<slug>/settings/danger/archive/
    Archive tournament. Same rules as every other stage change: only a finished or cancelled event.
    """

    def post(self, request, slug):
        allowed, reason = TournamentLifecycleService.can_transition(self.tournament, Tournament.ARCHIVED)
        if not allowed:
            if self.tournament.status not in (Tournament.COMPLETED, Tournament.CANCELLED):
                reason = 'Finish or cancel the event first.'
            return Response({'error': reason}, status=status.HTTP_400_BAD_REQUEST)
        TournamentLifecycleService.transition(self.tournament.id, Tournament.ARCHIVED, actor=request.user)
        return Response({'message': 'Tournament archived', 'status': 'archived'})


# ------------------------------------------------------------------
# Discord Webhook Test
# ------------------------------------------------------------------

class DiscordWebhookTestView(TOCConfigurationView):
    """
    POST /api/toc/<slug>/settings/discord-webhook-test/
    Send a test message to verify the configured Discord webhook URL.
    """

    def post(self, request, slug):
        webhook_url = request.data.get('webhook_url') or getattr(self.tournament, 'discord_webhook_url', '')
        if not webhook_url:
            return Response(
                {'error': 'No webhook URL provided'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from apps.tournaments.services.discord_webhook import DiscordWebhookService
        result = DiscordWebhookService.test_webhook(webhook_url, self.tournament.name)
        if result.get('success'):
            return Response({'message': 'Test message sent successfully!', 'success': True})
        else:
            return Response(
                {'error': result.get('error', 'Unknown error'), 'success': False},
                status=status.HTTP_400_BAD_REQUEST,
            )
