"""
Smart Registration View — One-Click, Auto-Fill Registration

Replaces the multi-step wizard with a single intelligent page:
- All fields auto-filled from Profile, GamePassport, and Team data
- Missing fields highlighted for quick manual entry
- Payment handled inline (DeltaCoin auto-debit, or mobile payment proof)
- One-click submission when ready
"""

from deltacrown.branding import brand_copy

import logging
import math
import json
from decimal import Decimal
from datetime import timedelta

from django.shortcuts import render, redirect, get_object_or_404
from django.views import View
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import send_mass_mail
from django.conf import settings
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.utils import timezone
from django.db import IntegrityError, models as db_models, transaction
from django.http import Http404, JsonResponse

from apps.tournaments.models import Tournament, Registration, Payment
from apps.tournaments.models.smart_registration import (
    RegistrationQuestion, RegistrationAnswer, RegistrationDraft,
)
from apps.tournaments.models.form_configuration import TournamentFormConfiguration
from apps.tournaments.services.registration_service import RegistrationService
from apps.tournaments.services.payment_service import PaymentService
from apps.tournaments.services.registration_autofill import RegistrationAutoFillService
from apps.tournaments.services.eligibility_service import RegistrationEligibilityService
from apps.tournaments.services import passport_policy, quick_join_copy, quick_join_service
from apps.games.services import game_service
from apps.organizations.models import Team, TeamMembership

logger = logging.getLogger(__name__)

OFFICIAL_DISCORD_URL = "https://discord.gg/UaHRC8Cd"


def _visible_tournament(request, slug, select_game=False):
    """The tournament, or 404 when this person may not see it (a draft's registration wizard must not confirm it exists)."""
    from apps.tournaments.security.visibility import can_view_tournament
    qs = Tournament.objects.select_related('game') if select_game else Tournament.objects
    tournament = get_object_or_404(qs, slug=slug)
    if not can_view_tournament(request.user, tournament):
        raise Http404
    return tournament


class SmartRegistrationView(LoginRequiredMixin, View):
    """
    Smart one-page registration with auto-fill.

    GET: Auto-fill all data → render single smart page
    POST: Validate → create Registration + Payment → redirect to success
    """
    template_name = 'tournaments/registration/smart_register.html'

    def dispatch(self, request, *args, **kwargs):
        # Organizer-chosen entry (Quick Join link or Google Form) wins before the login wall.
        if request.method == 'GET':
            from apps.tournaments.services.registration_method import entry_redirect
            tournament = Tournament.objects.filter(slug=kwargs.get('slug') or kwargs.get('tournament_slug')).first()
            target = entry_redirect(tournament, request.GET.get('via', '')) if tournament else None
            if target:
                return redirect(target)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug=None, tournament_slug=None):
        actual_slug = slug or tournament_slug
        tournament = _visible_tournament(request, actual_slug, select_game=True)

        # Eligibility check
        eligibility = RegistrationEligibilityService.check_eligibility(tournament, request.user)
        if not eligibility['can_register']:
            return self._render_ineligible(request, tournament, eligibility)

        context = self._build_context(request, tournament, eligibility)
        return render(request, self.template_name, context)

    def post(self, request, slug=None, tournament_slug=None):
        actual_slug = slug or tournament_slug
        tournament = _visible_tournament(request, actual_slug, select_game=True)

        # Re-check eligibility
        eligibility = RegistrationEligibilityService.check_eligibility(tournament, request.user)
        if not eligibility['can_register']:
            messages.error(request, eligibility['reason'])
            return redirect('tournaments:detail', slug=actual_slug)

        # The event filled while this person was registering: never turn a "Register" into a waitlist place unasked.
        if eligibility.get('status') == 'full_waitlist' and request.POST.get('waitlist_ack') != '1':
            messages.warning(request, "This tournament just filled up. Nothing was submitted - review the form and choose Join Waitlist if you want a waitlist place.")
            return render(request, self.template_name, self._build_context(request, tournament, eligibility))

        try:
            # One transaction: a late lineup/roster failure must not leave an orphan registration row.
            with transaction.atomic():
                registration = self._process_registration(request, tournament, eligibility)
            try:
                self._send_registration_success_emails(request, tournament, registration)
            except Exception as mail_error:
                logger.warning(
                    "Registration success email dispatch failed for registration %s: %s",
                    getattr(registration, 'id', 'unknown'),
                    mail_error,
                    exc_info=True,
                )
            return redirect('tournaments:dynamic_registration_success', tournament_slug=actual_slug, registration_id=registration.id)
        except ValidationError as e:
            error_msg = e.message if hasattr(e, 'message') else str(e)
            messages.error(request, error_msg)
            context = self._build_context(request, tournament, eligibility)
            return render(request, self.template_name, context)
        except IntegrityError:
            # Concurrent double submit: the unique constraint kept one registration.
            messages.info(request, "You're already registered for this tournament.")
            return redirect('tournaments:detail', slug=actual_slug)
        except Exception as e:
            logger.exception(f"Registration failed for {request.user.username} in {actual_slug}: {e}")
            messages.error(request, "Something went wrong. Please try again.")
            context = self._build_context(request, tournament, eligibility)
            return render(request, self.template_name, context)

    # ──────────────────────────────────────────────
    # Context Builder
    # ──────────────────────────────────────────────

    def _build_context(self, request, tournament, eligibility=None):
        user = request.user
        is_team = tournament.participation_type == Tournament.TEAM

        # Guest team detection
        is_guest_mode = (
            request.GET.get('guest') == '1'
            or request.POST.get('registration_type') == 'guest_team'
        )
        allows_guest = getattr(tournament, 'max_guest_teams', 0) and tournament.max_guest_teams > 0
        is_guest_team = is_team and allows_guest and is_guest_mode
        
        # Guest team slot info
        guest_slots_remaining = 0
        if allows_guest:
            current_guest_count = Registration.objects.filter(
                tournament=tournament,
                is_guest_team=True,
                is_deleted=False,
            ).exclude(
                status__in=[Registration.CANCELLED, Registration.REJECTED]
            ).count()
            guest_slots_remaining = max(0, tournament.max_guest_teams - current_guest_count)
        
        # Waitlist info
        is_waitlist = eligibility and eligibility.get('status') == 'full_waitlist'
        waitlist_mode_requested = str(request.GET.get('waitlist', '')).strip().lower() in ('1', 'true', 'yes')
        waitlist_count = Registration.objects.filter(
            tournament=tournament,
            status=Registration.WAITLISTED,
            is_deleted=False,
        ).count() if is_waitlist else 0
        requires_payment_now = bool(tournament.has_entry_fee and not is_waitlist)
        submit_action_label = 'Join Waitlist' if is_waitlist else ('Register Team' if is_team else 'Register Now')
        submit_title_label = 'Join Waitlist' if is_waitlist else 'Register'
        start_step_key = 'review' if (is_waitlist and waitlist_mode_requested and not is_team) else ''

        # Game theme
        canonical_slug = game_service.normalize_slug(tournament.game.slug)
        game_spec = game_service.get_game(canonical_slug)
        game_color = getattr(game_spec, 'primary_color', '#06b6d4') if game_spec else '#06b6d4'
        game_color_rgb = getattr(game_spec, 'primary_color_rgb', '6, 182, 212') if game_spec else '6, 182, 212'

        # Determine team (for team tournaments)
        team = None
        roster_members = []
        user_teams = []

        if is_team:
            team, user_teams = self._resolve_team(request, tournament)
            if team:
                roster_members = list(
                    TeamMembership.objects.filter(
                        team=team,
                        status=TeamMembership.Status.ACTIVE
                    ).select_related('user__profile').order_by('role', '-joined_at')
                )

                # ── Attach game passport data per member ──
                if roster_members:
                    from apps.user_profile.models_main import GameProfile, SocialLink
                    member_user_ids = [m.user_id for m in roster_members]
                    passports = {
                        gp.user_id: gp
                        for gp in GameProfile.objects.filter(
                            user_id__in=member_user_ids,
                            game=tournament.game,
                            status=GameProfile.STATUS_ACTIVE,
                        )
                    }

                    # Prefetch discord social links for Player Info tab
                    discord_links = {}
                    try:
                        for sl in SocialLink.objects.filter(
                            user_id__in=member_user_ids,
                            platform='discord',
                        ):
                            discord_links[sl.user_id] = sl.handle or sl.url or ''
                    except Exception:
                        pass  # SocialLink may not exist yet

                    for member in roster_members:
                        gp = passports.get(member.user_id)
                        member._game_passport = gp  # attach for template access
                        member.gp_ign = gp.ign if gp else ''
                        member.gp_discriminator = gp.discriminator if gp else ''
                        # Build full Game ID on the fly (ign + discriminator)
                        if gp and gp.ign:
                            if gp.discriminator:
                                disc = gp.discriminator
                                if not disc.startswith('#') and not disc.startswith('-'):
                                    disc = f'#{disc}'
                                member.gp_in_game_name = f"{gp.ign}{disc}"
                            else:
                                member.gp_in_game_name = gp.ign
                        else:
                            member.gp_in_game_name = ''
                        member.gp_rank_name = gp.rank_name if gp else ''
                        member.gp_rank_image_url = gp.rank_image.url if gp and gp.rank_image else ''
                        member.gp_platform = gp.platform if gp else ''
                        member.gp_region = gp.region if gp else ''
                        member.gp_main_role = gp.main_role if gp else ''
                        member.gp_matches_played = gp.matches_played if gp else 0
                        member.gp_win_rate = gp.win_rate if gp else 0
                        member.gp_kd_ratio = gp.kd_ratio if gp else None
                        member.gp_hours_played = gp.hours_played if gp else None
                        member.gp_has_passport = bool(gp)

                        # ── Attach user profile data for Player Info tab ──
                        profile = getattr(member.user, 'profile', None)
                        member.profile_full_name = getattr(profile, 'real_full_name', '') or ''
                        member.profile_email = getattr(member.user, 'email', '') or ''
                        member.profile_discord = discord_links.get(member.user_id, '')
                        member.profile_pronouns = getattr(profile, 'pronouns', '') or ''
                        member.profile_phone = getattr(profile, 'phone', '') or ''
                        member.profile_country = str(getattr(profile, 'country', '') or '')
                        member.profile_gender = getattr(profile, 'gender', '') or ''
                        dob = getattr(profile, 'date_of_birth', None)
                        member.profile_dob = dob.isoformat() if dob else ''

        # ── Pre-group roster members by category (avoids 3x template loops) ──
        _staff_roles = {'COACH', 'HEAD_COACH', 'MANAGER', 'ANALYST', 'SCOUT'}
        roster_starters = [m for m in roster_members if m.roster_slot != 'SUBSTITUTE' and m.role not in _staff_roles]
        roster_substitutes = [m for m in roster_members if m.roster_slot == 'SUBSTITUTE']
        roster_staff = [m for m in roster_members if m.role in _staff_roles]

        # ── Form Configuration (organizer-defined) ──
        form_config = TournamentFormConfiguration.get_or_create_for_tournament(tournament)
        form_config_ctx = form_config.to_template_context()
        communication_channels = form_config.get_communication_channels()
        contact_channel_requirements: dict[str, bool] = {}
        contact_channel_labels: dict[str, str] = {
            'phone': 'Phone',
            'whatsapp': 'WhatsApp',
            'discord': 'Discord',
            'email': 'Email',
        }
        contact_channel_placeholders: dict[str, str] = {
            'phone': '+880 1XXX-XXXXXX',
            'whatsapp': '+880 1XXX-XXXXXX',
            'discord': 'username#0000 or username',
            'email': 'name@example.com',
        }
        for channel in communication_channels:
            key = str(channel.get('key') or '').strip().lower()
            if not key:
                continue
            contact_channel_requirements[key] = bool(channel.get('required'))
            label = str(channel.get('label') or '').strip()
            if label:
                contact_channel_labels[key] = label
            elif key not in contact_channel_labels:
                contact_channel_labels[key] = key.title()
            placeholder = str(channel.get('placeholder') or '').strip()
            if placeholder:
                contact_channel_placeholders[key] = placeholder

        # Contact field visibility is driven by organizer config with channel-aware fallbacks.
        # This prevents required channels from being hidden in runtime registration screens.
        contact_channel_keys = set(contact_channel_labels.keys())
        contact_field_visibility = {
            'team_phone': bool(form_config.enable_captain_phone_field or 'phone' in contact_channel_keys),
            'team_whatsapp': bool(form_config.enable_captain_whatsapp_field or 'whatsapp' in contact_channel_keys),
            'team_discord': bool(form_config.enable_captain_discord_field or 'discord' in contact_channel_keys),
            'team_preferred_contact': bool(
                form_config.enable_preferred_communication or form_config.enable_preferred_contact_field
            ),
            'solo_phone': bool(form_config.enable_phone_field or 'phone' in contact_channel_keys),
            'solo_whatsapp': bool('whatsapp' in contact_channel_keys),
            'solo_discord': bool(form_config.enable_discord_field or 'discord' in contact_channel_keys),
            'solo_preferred_contact': bool(
                form_config.enable_preferred_contact_field or form_config.enable_preferred_communication
            ),
        }
        required_contact_channels = sorted([
            key for key, required in contact_channel_requirements.items() if required
        ])

        # ── Game Roster Config (game-specific limits) ──
        roster_config = {}
        try:
            rl = game_service.get_roster_limits(tournament.game)
            roster_config = {
                'min_team_size': rl.get('min_team_size', 1),
                'max_team_size': rl.get('max_team_size', 5),
                'min_substitutes': rl.get('min_substitutes', 0),
                'max_substitutes': rl.get('max_substitutes', 2),
                'min_roster_size': rl.get('min_roster_size', 1),
                'max_roster_size': rl.get('max_roster_size', 10),
                'allow_coaches': rl.get('allow_coaches', True),
                'max_coaches': rl.get('max_coaches', 1),
                'allow_analysts': rl.get('allow_analysts', False),
                'max_analysts': rl.get('max_analysts', 0),
                'team_size_display': f"{rl.get('max_team_size', 5)}v{rl.get('max_team_size', 5)}" if rl.get('min_team_size') == rl.get('max_team_size') else f"{rl.get('min_team_size', 1)}-{rl.get('max_team_size', 5)}",
            }
        except Exception:
            roster_config = {
                'min_team_size': 5, 'max_team_size': 5,
                'min_substitutes': 0, 'max_substitutes': 2,
                'min_roster_size': 5, 'max_roster_size': 10,
                'allow_coaches': True, 'max_coaches': 1,
                'allow_analysts': False, 'max_analysts': 0,
                'team_size_display': '5v5',
            }

        # ── Roster role positions (game-specific from GameRole) ──
        roster_roles = []
        try:
            from apps.games.models import GameRole
            roster_roles = list(
                GameRole.objects.filter(
                    game=tournament.game,
                    is_active=True,
                ).order_by('order', 'role_name').values('role_name', 'role_code', 'icon', 'color', 'description')
            )
        except Exception:
            pass

        # Auto-fill via service
        autofill_data = RegistrationAutoFillService.get_autofill_data(user, tournament, team)
        completion = RegistrationAutoFillService.get_completion_percentage(autofill_data)
        missing_fields = RegistrationAutoFillService.get_missing_fields(autofill_data)

        # Build flat field dict for template
        fields = self._build_fields(user, tournament, autofill_data, game_spec)

        # Count filled vs missing for the fields we actually display
        display_keys = [
            'full_name', 'display_name', 'email', 'phone', 'discord', 'country',
            'game_id', 'platform_server', 'rank'
        ]
        filled_count = sum(1 for k in display_keys if fields.get(k, {}).get('value'))
        missing_count = sum(1 for k in display_keys if not fields.get(k, {}).get('value'))
        total_fields = len(display_keys)
        readiness = int((filled_count / total_fields) * 100) if total_fields else 100

        # Readiness ring calculations (SVG circumference for r=34)
        circumference = round(2 * math.pi * 34, 2)
        dash_offset = round(circumference * (1 - readiness / 100), 2)

        # Section completeness
        identity_complete = all(
            fields.get(k, {}).get('value')
            for k in ['full_name', 'display_name', 'email']
        )
        game_complete = bool(fields.get('game_id', {}).get('value'))

        # DeltaCoin check
        deltacoin_can_afford = False
        deltacoin_balance = 0
        if requires_payment_now:
            try:
                dc_check = PaymentService.can_use_deltacoin(user, int(tournament.entry_fee_amount))
                deltacoin_can_afford = dc_check['can_afford']
                deltacoin_balance = dc_check['balance']
            except Exception:
                pass

        # Game ID label + help text (from game constants / model attributes)
        game_obj = tournament.game
        game_id_label = getattr(game_obj, 'game_id_label', '') or 'Game ID'
        game_id_placeholder = getattr(game_obj, 'game_id_placeholder', '') or 'Your in-game name/ID'
        # Fetch help text from game constants for the passport add UI.
        try:
            from apps.games.constants import SUPPORTED_GAMES
            _gconst = SUPPORTED_GAMES.get(game_obj.slug, {})
            game_id_help = _gconst.get('id_help', '') or ''
        except Exception:
            game_id_help = ''

        # Section completeness for progressive disclosure summary bar
        section_flags = [
            ('identity', identity_complete),
            ('game', game_complete),
        ]
        if is_team:
            section_flags.append(('team', team is not None))
        section_flags.append(('contact', True))   # always has a default
        section_flags.append(('details', True))    # read-only info
        if requires_payment_now:
            section_flags.append(('payment', False))  # needs user action
        section_flags.append(('terms', False))  # needs checkboxes

        sections_total = len(section_flags)
        sections_complete = sum(1 for _, done in section_flags if done)
        sections_needing_input = sections_total - sections_complete

        # ── Custom Questions ──
        custom_questions = list(
            RegistrationQuestion.objects.filter(
                db_models.Q(tournament=tournament) | db_models.Q(game=tournament.game, tournament__isnull=True),
                is_active=True,
            ).order_by('order', 'id')
        )
        # Filter by scope: for solo tournaments, exclude team-level questions
        if not is_team:
            custom_questions = [q for q in custom_questions if q.scope != RegistrationQuestion.TEAM_LEVEL]

        passport_optional = not is_team and not passport_policy.passport_required(tournament)
        identity_fields = []
        messenger_state = 'hidden'
        if not is_team and tournament.game:
            passport = quick_join_service.existing_passport(user, tournament.game)
            messenger_state = quick_join_service.messenger_state(tournament)
            if passport or passport_optional:  # ask only for what the Passport does not already hold
                identity_fields = [f for f in passport_policy.open_fields(tournament, passport) if not f.locked]
                for f in identity_fields:  # keep what was typed when the form comes back with an error
                    f.value = request.POST.get(f.name, '')
                    f.guide = quick_join_copy.field_help(tournament.game, f.name, 'en')
                    f.guide_bn = quick_join_copy.field_help(tournament.game, f.name, 'bn')

        return {
            'passport_optional': passport_optional,
            'identity_fields': identity_fields,
            'messenger_state': messenger_state,
            'messenger_value': request.POST.get('messenger', ''),
            'tournament': tournament,
            'game_spec': game_spec,
            'game_color': game_color,
            'game_color_rgb': game_color_rgb,
            'registration_type': 'team' if is_team else 'solo',
            'fields': fields,
            'readiness': readiness,
            'filled_count': filled_count,
            'missing_count': missing_count,
            'total_fields': total_fields,
            'circumference': circumference,
            'dash_offset': dash_offset,
            'identity_complete': identity_complete,
            'game_complete': game_complete,
            'team': team,
            'roster_members': roster_members,
            'roster_starters': roster_starters,
            'roster_substitutes': roster_substitutes,
            'roster_staff': roster_staff,
            'user_teams': user_teams,
            'deltacoin_can_afford': deltacoin_can_afford,
            'deltacoin_balance': deltacoin_balance,
            'game_id_label': game_id_label,
            'game_id_placeholder': game_id_placeholder,
            'game_id_help': game_id_help,
            'sections_complete': sections_complete,
            'sections_total': sections_total,
            'sections_needing_input': sections_needing_input,
            'custom_questions': custom_questions,
            'refund_policy': tournament.refund_policy,
            'refund_policy_display': tournament.get_refund_policy_display(),
            'refund_policy_text': tournament.refund_policy_text,
            # Guest team context
            'is_guest_team': is_guest_team,
            'allows_guest_teams': allows_guest,
            'guest_slots_remaining': guest_slots_remaining,
            'max_guest_teams': getattr(tournament, 'max_guest_teams', 0),
            # Waitlist context
            'is_waitlist': is_waitlist,
            'waitlist_mode_requested': waitlist_mode_requested,
            'waitlist_count': waitlist_count,
            'requires_payment_now': requires_payment_now,
            'submit_action_label': submit_action_label,
            'submit_title_label': submit_title_label,
            'start_step_key': start_step_key,
            # Display name override
            'allow_display_name_override': getattr(tournament, 'allow_display_name_override', False),
            # ── NEW: Form configuration (organizer-defined) ──
            'form_config': form_config_ctx,
            'contact_channel_requirements': contact_channel_requirements,
            'contact_channel_labels': contact_channel_labels,
            'contact_channel_placeholders': contact_channel_placeholders,
            'contact_field_visibility': contact_field_visibility,
            'required_contact_channels': required_contact_channels,
            # ── NEW: Game roster config ──
            'roster_config': roster_config,
            'roster_roles': roster_roles,
            # ── NEW: Payment methods from tournament (backed by TournamentPaymentMethod) ──
            'payment_methods': self._get_payment_methods_context(tournament),
        }

    @staticmethod
    def _get_payment_methods_context(tournament):
        """
        Build payment methods context from TournamentPaymentMethod model.
        Falls back to a simple method list if no detailed config exists.
        """
        from apps.tournaments.models.payment_config import TournamentPaymentMethod
        configs = TournamentPaymentMethod.for_checkout(tournament)

        methods = []
        for cfg in configs:
            methods.append({
                'method': cfg.method,
                'label': cfg.get_method_display(),
                'account_number': cfg.get_account_number(),
                'account_name': getattr(cfg, f'{cfg.method}_account_name', '') or (cfg.bank_account_name if cfg.method == 'bank_transfer' else ''),
                'account_type': getattr(cfg, f'{cfg.method}_account_type', '') if cfg.method != 'bank_transfer' else '',
                'instructions': cfg.get_instructions(),
                'requires_reference': cfg.requires_reference(),
                # Bank-specific extras
                'bank_name': cfg.bank_name if cfg.method == 'bank_transfer' else '',
                'bank_branch': cfg.bank_branch if cfg.method == 'bank_transfer' else '',
                'bank_routing_number': cfg.bank_routing_number if cfg.method == 'bank_transfer' else '',
            })
        return methods

    def _build_fields(self, user, tournament, autofill_data, game_spec):
        """
        Build a flat field dictionary for the template.

        Each field: { value, locked, source }
        """
        effective_user = getattr(getattr(self, 'request', None), 'user', None) or user
        profile = getattr(effective_user, 'profile', None)

        # Resolve current-game passport directly for deterministic prefill.
        passport = None
        try:
            from apps.user_profile.models import GameProfile
            passport = (
                GameProfile.objects.filter(
                    user=effective_user,
                    game=tournament.game,
                )
                .only('platform', 'region', 'rank_name', 'verification_status', 'locked_until')
                .order_by('-updated_at')
                .first()
            )
        except Exception as e:
            logger.exception("Passport prefill query failed for user=%s tournament=%s: %s", getattr(effective_user, 'id', None), getattr(tournament, 'id', None), e)

        # Player identity
        full_name = effective_user.get_full_name() or ''
        if not full_name and profile:
            full_name = getattr(profile, 'real_full_name', '') or ''

        # Game ID from autofill (passport)
        game_id_val = ''
        game_id_locked = False
        if 'player_id' in autofill_data and autofill_data['player_id'].value:
            game_id_val = autofill_data['player_id'].value
            game_id_locked = True  # From passport = verified
        elif 'ign' in autofill_data and autofill_data['ign'].value:
            game_id_val = autofill_data['ign'].value
            game_id_locked = True

        # Platform/server
        platform_choices = []
        rank_choices = []
        try:
            game_obj = tournament.game
        except Exception:
            game_obj = None
        if game_obj and hasattr(game_obj, 'platforms') and game_obj.platforms:
            platform_choices = list(game_obj.platforms)
        if game_obj and getattr(game_obj, 'has_rank_system', False) and getattr(game_obj, 'available_ranks', None):
            rank_choices = list(game_obj.available_ranks)

        def _resolve_platform_default(raw_value):
            if raw_value is None:
                return ''
            raw = str(raw_value).strip()
            if not raw:
                return ''
            if not platform_choices:
                return raw

            choice_values = [str(v).strip() for v in platform_choices]
            lowered_map = {v.lower(): v for v in choice_values if v}
            aliases = {
                'pc': 'pc',
                'desktop': 'pc',
                'mobile': 'mobile',
                'phone': 'mobile',
                'ps5': 'ps5',
                'playstation': 'ps5',
                'xbox': 'xbox',
                'switch': 'switch',
            }

            key = raw.lower()
            if key in lowered_map:
                return lowered_map[key]

            alias = aliases.get(key)
            if alias and alias in lowered_map:
                return lowered_map[alias]

            for value in choice_values:
                if raw.lower() in value.lower() or value.lower() in raw.lower():
                    return value
            return raw

        platform_val = ''
        if 'platform' in autofill_data and autofill_data['platform'].value:
            platform_val = autofill_data['platform'].value
        elif 'server' in autofill_data and autofill_data['server'].value:
            platform_val = autofill_data['server'].value
        elif passport and passport.platform:
            platform_val = passport.platform
        elif passport and passport.region:
            platform_val = passport.region
        elif getattr(tournament, 'platform', None):
            platform_val = getattr(tournament, 'platform')
        platform_val = _resolve_platform_default(platform_val)

        # Rank
        rank_val = ''
        rank_locked = False
        if 'rank' in autofill_data and autofill_data['rank'].value:
            rank_val = autofill_data['rank'].value
            rank_locked = True
        elif passport and passport.rank_name:
            rank_val = passport.rank_name
            rank_locked = True

        # Age (derive from DOB)
        age_val = ''
        if 'age' in autofill_data and autofill_data['age'].value not in (None, ''):
            age_val = autofill_data['age'].value
        elif getattr(getattr(effective_user, 'profile', None), 'date_of_birth', None):
            dob = effective_user.profile.date_of_birth
            today = timezone.now().date()
            age_val = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

        # Discord — try autofill, then profile
        discord_val = ''
        if 'discord' in autofill_data and autofill_data['discord'].value:
            discord_val = autofill_data['discord'].value
        elif profile:
            discord_val = getattr(profile, 'discord_id', '') or getattr(profile, 'discord', '') or ''

        # WhatsApp
        whatsapp_val = ''
        if 'whatsapp' in autofill_data and autofill_data['whatsapp'].value:
            whatsapp_val = autofill_data['whatsapp'].value
        elif profile:
            whatsapp_val = getattr(profile, 'whatsapp', '') or ''

        # Phone
        phone_val = ''
        if 'phone' in autofill_data and autofill_data['phone'].value:
            phone_val = autofill_data['phone'].value
        elif profile:
            phone_val = getattr(profile, 'phone', '') or ''

        # Country
        country_val = ''
        if 'country' in autofill_data and autofill_data['country'].value:
            country_val = autofill_data['country'].value
        elif profile:
            country_val = str(getattr(profile, 'country', '') or '')

        preferred_contact = 'email'
        if discord_val:
            preferred_contact = 'discord'
        elif phone_val:
            preferred_contact = 'phone'
        elif whatsapp_val:
            preferred_contact = 'whatsapp'

        fields = {
            'full_name': {
                'value': full_name,
                'locked': bool(full_name),
                'source': 'profile',
            },
            'display_name': {
                'value': effective_user.username,
                'locked': not getattr(tournament, 'allow_display_name_override', False),
                'source': 'username' if not getattr(tournament, 'allow_display_name_override', False) else 'editable',
            },
            'email': {
                'value': effective_user.email,
                'locked': True,
                'source': 'account',
            },
            'phone': {
                'value': phone_val,
                'locked': False,
                'source': 'profile',
            },
            'discord': {
                'value': discord_val,
                'locked': False,
                'source': 'profile',
            },
            'whatsapp': {
                'value': whatsapp_val,
                'locked': False,
                'source': 'profile',
            },
            'country': {
                'value': country_val,
                'locked': False,
                'source': 'profile',
            },
            'age': {
                'value': age_val,
                'locked': False,
                'source': 'profile',
            },
            'game_id': {
                'value': game_id_val,
                'locked': game_id_locked,
                'source': 'game_passport',
                # Locked means "saved on your passport"; only a provider check makes it verified.
                'verified': bool(passport and getattr(passport, 'verification_status', '') == 'VERIFIED'),
                'locked_until': getattr(passport, 'locked_until', None),
            },
            'platform_server': {
                'value': platform_val,
                'locked': False,
                'source': 'game_passport',
                'choices': platform_choices,
            },
            'rank': {
                'value': rank_val,
                'locked': rank_locked,
                'source': 'game_passport',
                'choices': rank_choices,
            },
            'preferred_contact': {
                'value': preferred_contact,
                'locked': False,
                'source': 'default',
            },
        }
        return fields

    def _resolve_team(self, request, tournament):
        """
        Resolve team for team tournaments.

        Permission logic mirrors ``_check_team_eligibility`` in the
        eligibility service.  A user can register a team if ANY of:
          1. Role is OWNER or MANAGER on the membership
          2. ``is_tournament_captain`` flag is set
          3. Granular ``register_tournaments`` permission in JSON overrides
          4. User created the team (``team.created_by == user``)
          5. User is CEO of the team's owning Organization
          6. User is CEO/MANAGER in the owning Organization's membership

        Returns (selected_team_or_None, list_of_user_teams).
        """
        user = request.user
        from django.db.models import Q
        from apps.organizations.models import Organization, OrganizationMembership

        # ── 1. Teams via direct membership ──────────────────────────────
        memberships = list(
            TeamMembership.objects.filter(
                user=user,
                status=TeamMembership.Status.ACTIVE,
                team__game_id=tournament.game_id,
                team__status='ACTIVE',
            ).select_related('team')
        )

        # Filter in Python: role/captain/granular permission
        direct_teams = {}          # team_id → Team
        for m in memberships:
            if (
                m.role in ['OWNER', 'MANAGER']
                or m.is_tournament_captain
                or m.has_permission('register_tournaments')
            ):
                direct_teams[m.team_id] = m.team

        # ── 2. Teams via org-level authority (CEO / org MANAGER) ────────
        ceo_org_ids = set(
            Organization.objects.filter(ceo=user).values_list('id', flat=True)
        )
        staff_org_ids = set(
            OrganizationMembership.objects.filter(
                user=user, role__in=['CEO', 'MANAGER']
            ).values_list('organization_id', flat=True)
        )
        all_org_ids = ceo_org_ids | staff_org_ids

        if all_org_ids:
            org_teams = Team.objects.filter(
                game_id=tournament.game_id,
                organization_id__in=all_org_ids,
                status='ACTIVE',
            )
            for t in org_teams:
                direct_teams.setdefault(t.id, t)

        # ── 3. Teams the user personally created ────────────────────────
        created_teams = Team.objects.filter(
            created_by=user,
            game_id=tournament.game_id,
            status='ACTIVE',
        )
        for t in created_teams:
            direct_teams.setdefault(t.id, t)

        user_teams = list(direct_teams.values())

        if not user_teams:
            return None, []

        # If only one team, auto-select
        if len(user_teams) == 1:
            return user_teams[0], user_teams

        # If team_id passed in request, use that
        team_id = request.GET.get('team_id') or request.POST.get('team_id')
        if team_id:
            try:
                tid = int(team_id)
                selected = direct_teams.get(tid)
                if selected:
                    return selected, user_teams
            except (ValueError, TypeError):
                pass

        return None, user_teams

    # ──────────────────────────────────────────────
    # Registration Processing
    # ──────────────────────────────────────────────

    def _process_registration(self, request, tournament, eligibility=None):
        """Process form submission: create Registration + Payment."""
        user = request.user
        is_team = tournament.participation_type == Tournament.TEAM
        
        # Detect guest team submission
        is_guest_team = request.POST.get('registration_type') == 'guest_team'

        # Collect form data
        form_data = request.POST

        # Server-side consent enforcement: reject direct POSTs without explicit agreement.
        terms_agreed = str(form_data.get('terms_agreed', '')).strip().lower()
        if terms_agreed not in ('1', 'true', 'on', 'yes'):
            raise ValidationError("You must accept the rules and terms before submitting.")

        # ── Load form configuration for toggle-aware processing ──
        form_config = TournamentFormConfiguration.get_or_create_for_tournament(tournament)

        # Build registration_data JSON — core fields always captured
        registration_data = {
            'full_name': form_data.get('full_name', '').strip(),
            'display_name': form_data.get('display_name', user.username),
            'email': form_data.get('email', user.email),
            'phone': form_data.get('phone', '').strip(),
            'discord': form_data.get('discord', '').strip(),
            'country': form_data.get('country', '').strip(),
            'game_id': form_data.get('game_id', '').strip(),
            'platform_server': form_data.get('platform_server', '').strip(),
            'rank': form_data.get('rank', '').strip(),
            'preferred_contact': form_data.get('preferred_contact', 'discord'),
            'terms_agreed': True,
            'terms_agreed_at': timezone.now().isoformat(),
        }

        # ── Coordinator delegation (v3 flow) ──
        coordinator_is_self = form_data.get('coordinator_is_self', 'true')
        registration_data['coordinator_is_self'] = coordinator_is_self == 'true'
        if coordinator_is_self != 'true':
            coordinator_member_id = form_data.get('coordinator_member_id', '').strip()
            if coordinator_member_id:
                registration_data['coordinator_member_id'] = int(coordinator_member_id)

        # ── Coordinator role ──
        if form_config.enable_coordinator_role:
            registration_data['coordinator_role'] = form_data.get('coordinator_role', '').strip()

        # ── Organizer-enabled solo fields ──
        if form_config.enable_age_field:
            age_raw = form_data.get('age', '').strip()
            if age_raw:
                try:
                    age_val = int(age_raw)
                    if age_val < 13 or age_val > 99:
                        raise ValidationError("Age must be between 13 and 99.")
                    registration_data['age'] = age_val
                except (ValueError, TypeError):
                    raise ValidationError("Please enter a valid age.")

        # ── Captain contact fields ──
        captain_whatsapp = (
            form_data.get('captain_whatsapp', '').strip()
            or form_data.get('whatsapp', '').strip()
            or form_data.get('comm_whatsapp', '').strip()
        )
        captain_phone = (
            form_data.get('captain_phone', '').strip()
            or form_data.get('phone', '').strip()
            or form_data.get('comm_phone', '').strip()
        )
        captain_discord = (
            form_data.get('captain_discord', '').strip()
            or form_data.get('discord', '').strip()
            or form_data.get('comm_discord', '').strip()
        )
        if form_config.enable_captain_display_name_field:
            registration_data['captain_display_name'] = form_data.get('captain_display_name', '').strip()
        if form_config.enable_captain_whatsapp_field:
            registration_data['captain_whatsapp'] = captain_whatsapp
        if form_config.enable_captain_phone_field:
            registration_data['captain_phone'] = captain_phone
        if form_config.enable_captain_discord_field:
            registration_data['captain_discord'] = captain_discord

        # ── Dynamic communication channels ──
        channels = form_config.get_communication_channels()
        if channels:
            comms_data = {}
            for channel in channels:
                key = channel.get('key', '')
                if key:
                    # Check both comm_<key> (dynamic field) and <key> (static field)
                    val = (
                        form_data.get(f'comm_{key}', '').strip()
                        or form_data.get(key, '').strip()
                    )
                    # Also check captain_<key> variant (e.g. captain_whatsapp)
                    if not val:
                        val = form_data.get(f'captain_{key}', '').strip()
                    if val:
                        comms_data[key] = val
                    # Validate required channels
                    if channel.get('required') and not val:
                        label = channel.get('label', key)
                        raise ValidationError(f"{label} is required.")
            if comms_data:
                registration_data['communication_channels'] = comms_data

        # ── Team-specific fields ──
        if is_team:
            if form_config.enable_team_region_field:
                registration_data['team_region'] = form_data.get('team_region', '').strip()
            if form_config.enable_team_bio:
                registration_data['team_bio'] = form_data.get('team_bio', '').strip()
            # File uploads — store filenames; actual files stored via MEDIA_ROOT
            if form_config.enable_team_logo_upload and 'team_logo' in request.FILES:
                logo_file = request.FILES['team_logo']
                if logo_file.size > 5 * 1024 * 1024:
                    raise ValidationError("Team logo file must be under 5MB.")
                registration_data['team_logo_filename'] = logo_file.name
            if form_config.enable_team_banner_upload and 'team_banner' in request.FILES:
                banner_file = request.FILES['team_banner']
                if banner_file.size > 10 * 1024 * 1024:
                    raise ValidationError("Team banner file must be under 10MB.")
                registration_data['team_banner_filename'] = banner_file.name

        # ── Payment extra fields (stored in registration_data, not Payment) ──
        if tournament.has_entry_fee:
            if form_config.enable_payment_mobile_number_field:
                registration_data['payment_mobile_number'] = form_data.get('payment_mobile_number', '').strip()
            if form_config.enable_payment_notes_field:
                registration_data['payment_notes'] = form_data.get('payment_notes', '').strip()

        # ── Auto-populate game_id from passport for team registrations ──
        # Team flow has no Profile step, so game_id won't be in form data.
        # Resolve it from the captain's (registering user's) game passport.
        if not registration_data['game_id'] and (is_team or is_guest_team):
            try:
                from apps.user_profile.services.game_passport_service import GamePassportService
                passport = GamePassportService.get_passport(user, tournament.game.slug)
                if passport and passport.ign:
                    gid = passport.ign
                    if passport.discriminator:
                        disc = passport.discriminator
                        if not disc.startswith('#') and not disc.startswith('-'):
                            disc = f'#{disc}'
                        gid = f"{passport.ign}{disc}"
                    registration_data['game_id'] = gid
            except Exception:
                pass  # fall through to the validation below

        # A solo entrant needs a Passport unless the organizer made it optional for this event; then the game ID
        # typed here belongs to this registration only. The event's field rules apply either way.
        if not is_team and not is_guest_team and tournament.game:
            required = passport_policy.passport_required(tournament)
            if required:
                passport_policy.require_passport_exists(tournament, user)
            # Nothing to collect for a game without Passports where the organizer left the requirement on.
            if not required or quick_join_service.existing_passport(user, tournament.game):
                try:
                    registration_data.update(passport_policy.entry_identity(tournament, user, form_data))
                except quick_join_service.QuickJoinError as exc:
                    fields = quick_join_service.identity_fields(tournament.game, None, tournament)
                    raise ValidationError(passport_policy.identity_error_text(exc, fields))
            state = quick_join_service.messenger_state(tournament)
            messenger = form_data.get('messenger', '').strip()[:80]
            if state == 'required' and not messenger:
                raise ValidationError('Messenger name is required.')
            if state != 'hidden' and messenger:
                registration_data['messenger_name'] = messenger

        # Validate required fields
        if not registration_data['game_id']:
            raise ValidationError("Game ID is required for registration.")

        # Team ID / Guest team data
        team_id = None
        guest_team_data = None
        
        if is_guest_team:
            # Collect guest team fields
            guest_team_data = {
                'team_name': form_data.get('guest_team_name', '').strip(),
                'team_tag': form_data.get('guest_team_tag', '').strip(),
                'justification': form_data.get('guest_team_justification', '').strip(),
                'members': [],
            }
            
            # Collect member fields (dynamic rows, indexed 0..N)
            idx = 0
            while True:
                member_gid = form_data.get(f'member_game_id_{idx}', '').strip()
                member_name = form_data.get(f'member_display_name_{idx}', '').strip()
                member_role = form_data.get(f'member_role_{idx}', '').strip().lower() or 'starter'
                if not member_gid and not member_name:
                    break
                if member_gid:
                    guest_team_data['members'].append({
                        'game_id': member_gid,
                        'display_name': member_name or member_gid,
                        'role': member_role,
                    })
                idx += 1
                if idx > 20:  # safety cap
                    break
        elif is_team:
            team_id_str = form_data.get('team_id', '')
            if not team_id_str:
                raise ValidationError("Please select a team for registration.")
            try:
                team_id = int(team_id_str)
            except (ValueError, TypeError):
                raise ValidationError("Invalid team selection.")

            # Re-verify team ownership — prevent team_id tampering
            resolved_team, user_teams = self._resolve_team(request, tournament)
            valid_team_ids = {t.id for t in user_teams}
            if team_id not in valid_team_ids:
                raise ValidationError("You don't have permission to register this team.")

            # ── Validate coordinator is an active roster member ──
            if not registration_data.get('coordinator_is_self', True):
                coord_mid = registration_data.get('coordinator_member_id')
                if coord_mid:
                    is_active_member = TeamMembership.objects.filter(
                        id=coord_mid,
                        team_id=team_id,
                        status=TeamMembership.Status.ACTIVE,
                    ).exists()
                    if not is_active_member:
                        raise ValidationError(
                            "The designated coordinator must be an active member of the team roster."
                        )
                else:
                    raise ValidationError("Please select a coordinator from your team roster.")

            # ── Pre-check duplicate game IDs for team roster ──
            try:
                roster_qs = TeamMembership.objects.filter(
                    team_id=team_id,
                    status=TeamMembership.Status.ACTIVE,
                ).select_related('user')

                try:
                    from apps.user_profile.models_main import GameProfile
                    _roster_user_ids = [m.user_id for m in roster_qs]
                    _passports_map = {
                        gp.user_id: gp
                        for gp in GameProfile.objects.filter(
                            user_id__in=_roster_user_ids,
                            game=tournament.game,
                            status=GameProfile.STATUS_ACTIVE,
                        )
                    }
                except Exception:
                    _passports_map = {}

                for member in roster_qs:
                    mid = str(member.id)
                    member_game_id = form_data.get(f'member_{mid}_game_id', '').strip()
                    if not member_game_id:
                        _gp = _passports_map.get(member.user_id)
                        if _gp and _gp.ign:
                            _gid = _gp.ign
                            if _gp.discriminator:
                                _disc = _gp.discriminator
                                if not _disc.startswith('#') and not _disc.startswith('-'):
                                    _disc = f'#{_disc}'
                                _gid = f"{_gp.ign}{_disc}"
                            member_game_id = _gid
                    if member_game_id:
                        RegistrationService._check_duplicate_game_id(
                            tournament=tournament,
                            game_id=member_game_id,
                            exclude_user=None,
                        )
            except ValidationError:
                raise
            except Exception:
                logger.warning(
                    "Failed pre-check for duplicate game IDs (team_id=%s)",
                    team_id,
                    exc_info=True,
                )

        # Create registration via service
        registration = RegistrationService.register_participant(
            tournament_id=tournament.id,
            user=user,
            team_id=team_id,
            registration_data=registration_data,
            is_guest_team=is_guest_team,
            guest_team_data=guest_team_data,
            waitlist=request.POST.get('waitlist_ack') == '1',
        )

        # Note: Game passport is created upfront via the registration-page modal
        # which POSTs directly to /profile/api/passports/create/ (the single source
        # of truth). No silent fallback here — if the user reaches submission with
        # an empty game_id, the validation at the start of this method blocks them.

        # ── Capture Lineup Snapshot (team tournaments) ──
        if is_team and team_id:
            try:
                roster_qs = TeamMembership.objects.filter(
                    team_id=team_id,
                    status=TeamMembership.Status.ACTIVE,
                ).select_related('user__profile')

                # Get roster limits for validation
                try:
                    rl = game_service.get_roster_limits(tournament.game)
                    min_roster = rl.get('min_team_size', 1)
                    max_roster = rl.get('max_roster_size', 20)
                    min_starters = rl.get('min_team_size', 1)
                    max_starters = rl.get('max_team_size', min_starters)
                except Exception:
                    min_roster = 1
                    max_roster = 20
                    min_starters = 1
                    max_starters = 10

                active_count = roster_qs.count()
                if active_count < min_roster:
                    raise ValidationError(
                        f"Your team needs at least {min_roster} active members "
                        f"but only has {active_count}."
                    )
                if active_count > max_roster:
                    raise ValidationError(
                        f"Your team roster ({active_count}) exceeds the maximum "
                        f"of {max_roster} members."
                    )

                # Collect per-member form overrides (roster_slot, player_role)
                # roster_member_ids may be comma-separated string or multiple values
                raw_member_ids = form_data.getlist('roster_member_ids')
                submitted_member_ids = set()
                for raw_val in raw_member_ids:
                    for part in str(raw_val).split(','):
                        part = part.strip()
                        if part.isdigit():
                            submitted_member_ids.add(int(part))
                igl_member_id = form_data.get('igl_member_id', '').strip()

                # Batch-load game passports for roster members (for game_id fallback + missing flag)
                _STAFF_ROLES = {'HEAD_COACH', 'COACH', 'MANAGER', 'ANALYST', 'SCOUT'}
                try:
                    from apps.user_profile.models_main import GameProfile
                    _roster_user_ids = [m.user_id for m in roster_qs]
                    _passports_map = {
                        gp.user_id: gp
                        for gp in GameProfile.objects.filter(
                            user_id__in=_roster_user_ids,
                            game=tournament.game,
                            status=GameProfile.STATUS_ACTIVE,
                        )
                    }
                except Exception:
                    _passports_map = {}

                snapshot = []
                for member in roster_qs:
                    mid = str(member.id)

                    # ── Determine roster_slot ──
                    # Priority: form field > member model field > role-based default
                    roster_slot = form_data.get(f'member_{mid}_roster_slot', '').strip()
                    if not roster_slot:
                        # Use TeamMembership data as fallback
                        if member.role in ('HEAD_COACH', 'COACH'):
                            roster_slot = 'COACH'
                        elif member.role == 'MANAGER':
                            roster_slot = member.roster_slot or 'SUBSTITUTE'
                        else:
                            roster_slot = member.roster_slot or 'STARTER'

                    # ── Determine player_role ──
                    player_role = form_data.get(f'member_{mid}_player_role', '').strip()
                    if not player_role:
                        player_role = member.player_role or ''

                    member_entry = {
                        'user_id': member.user_id,
                        'username': member.user.username,
                        'role': member.role,
                        'display_name': member.display_name or member.user.get_full_name() or member.user.username,
                        'roster_slot': roster_slot,
                        'player_role': player_role,
                    }

                    # IGL designation
                    if igl_member_id == mid:
                        member_entry['is_igl'] = True

                    # Resolve game_id: form override → passport fallback → missing flag
                    member_game_id = form_data.get(f'member_{mid}_game_id', '').strip()
                    if member_game_id:
                        member_entry['game_id'] = member_game_id
                    else:
                        _gp = _passports_map.get(member.user_id)
                        if _gp and _gp.ign:
                            _gid = _gp.ign
                            if _gp.discriminator:
                                _disc = _gp.discriminator
                                if not _disc.startswith('#') and not _disc.startswith('-'):
                                    _disc = f'#{_disc}'
                                _gid = f"{_gp.ign}{_disc}"
                            member_entry['game_id'] = _gid
                        elif member.role not in _STAFF_ROLES:
                            member_entry['game_id_missing'] = True

                    # Capture avatar if available from profile
                    try:
                        if hasattr(member.user, 'profile') and member.user.profile:
                            profile = member.user.profile
                            member_entry['avatar'] = profile.get_avatar_url() or ''
                    except Exception:
                        member_entry['avatar'] = ''

                    snapshot.append(member_entry)

                # ── Validate starter count (excludes coaching staff) ──
                starter_count = sum(1 for e in snapshot if e.get('roster_slot') == 'STARTER')
                if starter_count < min_starters:
                    raise ValidationError(
                        f"This tournament requires at least {min_starters} "
                        f"starter{'s' if min_starters != 1 else ''}. "
                        f"Currently {starter_count} assigned."
                    )
                if starter_count > max_starters:
                    raise ValidationError(
                        f"This tournament allows at most {max_starters} "
                        f"starter{'s' if max_starters != 1 else ''}. "
                        f"Currently {starter_count} assigned."
                    )

                registration.lineup_snapshot = snapshot
                registration.save(update_fields=['lineup_snapshot'])
                logger.info(f"Lineup snapshot saved for registration {registration.id}: {len(snapshot)} members")

                # ── Sync Captain/IGL to TeamMembership ──
                # On this platform, Captain and IGL are the SAME unified role.
                # When the registrant designates a captain/IGL during registration,
                # update the team's is_tournament_captain accordingly.
                try:
                    new_captain_user_id = None

                    # 1) Explicit IGL from roster form
                    if igl_member_id:
                        igl_tm = roster_qs.filter(id=int(igl_member_id)).first()
                        if igl_tm:
                            new_captain_user_id = igl_tm.user_id

                    # 2) Coordinator role from registration data (captain_igl, captain, igl)
                    if not new_captain_user_id:
                        coord_role = registration_data.get('coordinator_role', '')
                        if 'captain' in coord_role.lower() or 'igl' in coord_role.lower():
                            coord_is_self = registration_data.get('coordinator_is_self', True)
                            coord_member_id = registration_data.get('coordinator_member_id')
                            if coord_is_self:
                                new_captain_user_id = request.user.id
                            elif coord_member_id:
                                coord_tm = roster_qs.filter(id=int(coord_member_id)).first()
                                if coord_tm:
                                    new_captain_user_id = coord_tm.user_id

                    if new_captain_user_id:
                        # Check if the captain actually changed
                        current_captain = roster_qs.filter(is_tournament_captain=True).first()
                        if not current_captain or current_captain.user_id != new_captain_user_id:
                            from django.db import transaction as db_transaction
                            with db_transaction.atomic():
                                # Clear old captain(s)
                                roster_qs.filter(is_tournament_captain=True).update(is_tournament_captain=False)
                                # Set new captain
                                updated = roster_qs.filter(user_id=new_captain_user_id).update(is_tournament_captain=True)
                                if updated:
                                    logger.info(
                                        f"Captain/IGL synced for team {registration.team_id}: "
                                        f"user {new_captain_user_id} is now tournament captain"
                                    )
                except Exception as e:
                    logger.warning(f"Failed to sync captain/IGL for reg {registration.id}: {e}", exc_info=True)
            except ValidationError:
                # Re-raise validation errors (roster size issues)
                raise
            except Exception as e:
                logger.error(f"Failed to capture lineup snapshot for reg {registration.id if registration else '?'}: {e}", exc_info=True)

        # Handle payment
        if tournament.has_entry_fee and registration.status != Registration.WAITLISTED:
            self._process_payment(request, registration, tournament)

        # ── Save Custom Question Answers ──
        custom_questions = RegistrationQuestion.objects.filter(
            db_models.Q(tournament=tournament) | db_models.Q(game=tournament.game, tournament__isnull=True),
            is_active=True,
        )
        if not is_team:
            custom_questions = custom_questions.exclude(scope=RegistrationQuestion.TEAM_LEVEL)

        answers_to_create = []
        for question in custom_questions:
            field_name = f'custom_q_{question.id}'
            if question.type == RegistrationQuestion.MULTI_SELECT:
                raw_value = form_data.getlist(field_name)
                value = raw_value if raw_value else []
            elif question.type == RegistrationQuestion.BOOLEAN:
                value = field_name in form_data
            elif question.type == RegistrationQuestion.FILE:
                if field_name in request.FILES:
                    # Store filename reference — file handling can be extended later
                    value = request.FILES[field_name].name
                else:
                    value = ''
            else:
                value = form_data.get(field_name, '').strip()

            # Validate required
            if question.is_required and not value:
                raise ValidationError(f'"{question.text}" is required.')

            if value or value == 0 or value is False:
                answers_to_create.append(RegistrationAnswer(
                    registration=registration,
                    question=question,
                    value=value if isinstance(value, (list, bool)) else str(value),
                    normalized_value=str(value).lower() if isinstance(value, str) else str(value),
                ))

        if answers_to_create:
            RegistrationAnswer.objects.bulk_create(answers_to_create)

        # P2-T07: Delete draft on successful registration
        RegistrationDraft.objects.filter(
            user=user,
            tournament=tournament,
            submitted=False,
        ).update(submitted=True)

        return registration

    def _send_registration_success_emails(self, request, tournament, registration):
        """Best-effort registration success email notifications."""
        recipients = set()

        # Primary registrant email
        primary_email = (getattr(request.user, 'email', '') or '').strip().lower()
        if primary_email:
            recipients.add(primary_email)

        # Team registrations also notify all active team members
        team = getattr(registration, 'team', None)
        if team:
            member_qs = TeamMembership.objects.filter(
                team=team,
                status=TeamMembership.Status.ACTIVE,
            ).select_related('user')
            for membership in member_qs:
                email = (getattr(membership.user, 'email', '') or '').strip().lower()
                if email:
                    recipients.add(email)

        if not recipients:
            return

        reg_code = (
            (getattr(registration, 'registration_number', '') or '').strip()
            or str(registration.id)
        )
        card_path = reverse(
            'tournaments:dynamic_registration_success',
            kwargs={'tournament_slug': tournament.slug, 'registration_id': registration.id},
        )
        hub_path = reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug})
        card_url = request.build_absolute_uri(card_path)
        hub_url = request.build_absolute_uri(hub_path)

        confirmed = registration.status == Registration.CONFIRMED
        subject = f"[{brand_copy('[[brand]]')}] {'You are in' if confirmed else 'Sign-up received'} - {tournament.name}"
        message = (
            ("Your sign-up is confirmed.\n\n" if confirmed else "We got your sign-up. The organizer still has to approve it, and we will notify you.\n\n")
            + f"Registration ID: {reg_code}\n"
            f"Your pass: {card_url}\n"
            f"Tournament Hub: {hub_url}\n"
        )

        # One message each, so teammates don't see each other's addresses.
        send_mass_mail(
            [(subject, message, getattr(settings, 'DEFAULT_FROM_EMAIL', None), [to]) for to in sorted(recipients)],
            fail_silently=True,
        )

    def _process_payment(self, request, registration, tournament):
        """Process payment for paid tournaments."""
        payment_method = request.POST.get('payment_method', '')

        if not payment_method:
            raise ValidationError("Please select a payment method.")

        # Resolve actual gateway from sub-method when "mobile" is selected
        if payment_method == 'mobile':
            payment_method = request.POST.get('payment_sub_method', '').strip() or 'bkash'

        amount = tournament.entry_fee_amount

        if payment_method == 'deltacoin':
            # Auto-debit DeltaCoin via PaymentService
            dc_check = PaymentService.can_use_deltacoin(request.user, int(amount))
            if not dc_check['can_afford']:
                raise ValidationError(
                    f"Insufficient {brand_copy('[[coins]]')} balance. You have {dc_check['balance']} DC but need {int(amount)} DC."
                )

            try:
                PaymentService.process_deltacoin_payment(
                    registration_id=registration.id,
                    user=request.user,
                    idempotency_key=f"reg-{registration.id}-deltacoin"
                )
            except Exception as e:
                logger.warning(f"{brand_copy('[[coins]]')} auto-processing failed: {e}")
                raise ValidationError(f"{brand_copy('[[coins]]')} payment failed: {e}")

        else:
            # Cash methods (bKash, Nagad, Rocket)
            transaction_id = request.POST.get('transaction_id', '').strip()
            if not transaction_id:
                raise ValidationError("Transaction ID is required for mobile payment.")

            # Handle payment proof upload
            payment_proof = ''
            if 'payment_proof' in request.FILES:
                proof_file = request.FILES['payment_proof']
                # Validate file size (5MB max)
                if proof_file.size > 5 * 1024 * 1024:
                    raise ValidationError("Payment proof file must be under 5MB.")
                payment_proof = proof_file

            payment = RegistrationService.submit_payment(
                registration_id=registration.id,
                payment_method=payment_method,
                amount=Decimal(str(amount)),
                transaction_id=transaction_id,
                payment_proof=payment_proof,
            )

    # ──────────────────────────────────────────────
    # Ineligible rendering
    # ──────────────────────────────────────────────

    def _render_ineligible(self, request, tournament, eligibility):
        """Render the ineligible page with reasons."""
        canonical_slug = game_service.normalize_slug(tournament.game.slug)
        game_spec = game_service.get_game(canonical_slug)
        game_color = getattr(game_spec, 'primary_color', '#06b6d4') if game_spec else '#06b6d4'
        game_color_rgb = getattr(game_spec, 'primary_color_rgb', '6, 182, 212') if game_spec else '6, 182, 212'

        reasons = [eligibility['reason']] if eligibility.get('reason') else []

        suggestions = []
        status = eligibility.get('status', '')
        if status == 'not_authenticated':
            suggestions.append('Log in or create an account to register.')
        elif status == 'already_registered':
            suggestions.append('You are already registered. Visit the tournament lobby.')
        elif status == 'team_already_registered':
            suggestions.append('Your team is already registered. Check with your team captain.')
        elif status == 'full':
            suggestions.append('This tournament is currently full. Check back for cancellations or join the waitlist.')
        elif status == 'registration_closed':
            suggestions.append('Registration is no longer open for this tournament.')
        elif status in ('no_team', 'no_eligible_team'):
            suggestions.append('Create or join a team for this game to register.')
            suggestions.append('Ask your team captain to register the team.')
        elif status == 'no_captain_permission':
            suggestions.append('Only team owners and managers can register a team.')
            suggestions.append('Ask your team captain to register, or request registration permission.')

        return render(request, 'tournaments/registration/smart_ineligible.html', {
            'tournament': tournament,
            'game_color': game_color,
            'game_color_rgb': game_color_rgb,
            'reasons': reasons,
            'suggestions': suggestions,
        })


class SmartRegistrationSuccessView(LoginRequiredMixin, View):
    """Registration success page with confetti."""

    def get(self, request, slug=None, tournament_slug=None, registration_id=None):
        actual_slug = slug or tournament_slug
        tournament = get_object_or_404(Tournament.objects.select_related('game'), slug=actual_slug)
        registration = get_object_or_404(
            Registration,
            id=registration_id,
            tournament=tournament,
        )

        # Security: only the registrant can see their success page
        if registration.user and registration.user != request.user:
            # Check team membership
            if registration.team:
                is_member = TeamMembership.objects.filter(
                    team=registration.team,
                    user=request.user,
                    status=TeamMembership.Status.ACTIVE
                ).exists()
                if not is_member:
                    messages.error(request, "You don't have access to this registration.")
                    return redirect('tournaments:detail', slug=actual_slug)
            else:
                messages.error(request, "You don't have access to this registration.")
                return redirect('tournaments:detail', slug=actual_slug)

        # Game colors
        canonical_slug = game_service.normalize_slug(tournament.game.slug)
        game_spec = game_service.get_game(canonical_slug)
        game_color = getattr(game_spec, 'primary_color', '#06b6d4') if game_spec else '#06b6d4'
        game_color_rgb = getattr(game_spec, 'primary_color_rgb', '6, 182, 212') if game_spec else '6, 182, 212'

        now = timezone.now()
        start_at = getattr(tournament, 'tournament_start', None)
        check_in_open_at = None
        check_in_close_at = None
        check_in_live = False
        if getattr(tournament, 'enable_check_in', False) and start_at:
            check_in_open_at = start_at - timedelta(minutes=int(getattr(tournament, 'check_in_minutes_before', 30) or 30))
            check_in_close_at = start_at - timedelta(minutes=int(getattr(tournament, 'check_in_closes_minutes_before', 0) or 0))
            check_in_live = check_in_open_at <= now <= check_in_close_at

        status_value = str(getattr(tournament, 'status', '') or '').lower()
        is_live_phase = status_value in {'live', 'ongoing', 'in_progress', 'active'}
        is_completed_phase = status_value in {'completed', 'finished'}
        is_paused_phase = status_value in {'paused', 'postponed'}
        is_cancelled_phase = status_value in {'cancelled', 'canceled'}

        discord_url = (
            (getattr(tournament, 'social_discord', '') or '').strip()
            or OFFICIAL_DISCORD_URL
        )
        registration_code = (
            (getattr(registration, 'registration_number', '') or '').strip()
            or str(registration.id)
        )
        is_waitlisted = registration.status == Registration.WAITLISTED
        waitlist_position = registration.waitlist_position
        if is_waitlisted and not waitlist_position:
            waitlist_position = Registration.objects.filter(
                tournament=tournament,
                status=Registration.WAITLISTED,
                is_deleted=False,
                created_at__lte=registration.created_at,
            ).count() or None
        payment_deadline_hours = int(getattr(tournament, 'payment_deadline_hours', 0) or 48)

        platform_value = getattr(tournament, 'platform', None)
        platform_labels: list[str] = []
        platform_choice_map = {
            str(key).lower(): str(label)
            for key, label in getattr(Tournament, 'PLATFORM_CHOICES', [])
        }

        if platform_value:
            parsed_platforms = None
            if isinstance(platform_value, list):
                parsed_platforms = platform_value
            else:
                raw_platform = str(platform_value).strip()
                if raw_platform.startswith('[') and raw_platform.endswith(']'):
                    try:
                        maybe_list = json.loads(raw_platform)
                        if isinstance(maybe_list, list):
                            parsed_platforms = maybe_list
                    except (TypeError, ValueError, json.JSONDecodeError):
                        parsed_platforms = None
                if parsed_platforms is None:
                    if ',' in raw_platform:
                        parsed_platforms = [item.strip() for item in raw_platform.split(',') if item and item.strip()]
                    else:
                        parsed_platforms = [raw_platform]

            for token in parsed_platforms or []:
                key = str(token).strip().lower()
                if not key:
                    continue
                label = platform_choice_map.get(key)
                if not label:
                    label = str(token).replace('_', ' ').strip().title()
                if label not in platform_labels:
                    platform_labels.append(label)

        platform_display_text = ', '.join(platform_labels)

        secret_digest = salted_hmac(
            'vip-pass-secret',
            f'{tournament.id}:{registration_code}:{registration.id}',
        ).hexdigest().upper()
        ticket_secret_code = f"DCX-{secret_digest[:12]}"
        qr_payload = request.build_absolute_uri(
            f"{request.path}?rid={registration_code}&sig={ticket_secret_code}"
        )

        return render(request, 'tournaments/registration/smart_success.html', {
            'tournament': tournament,
            'registration': registration,
            'team': registration.team,
            'game_color': game_color,
            'game_color_rgb': game_color_rgb,
            'discord_url': discord_url,
            'official_discord_url': OFFICIAL_DISCORD_URL,
            'registration_code': registration_code,
            'is_waitlisted': is_waitlisted,
            'waitlist_position': waitlist_position,
            'waitlist_payment_deadline_hours': payment_deadline_hours,
            'platform_display_text': platform_display_text,
            'ticket_secret_code': ticket_secret_code,
            'ticket_qr_payload': qr_payload,
            'check_in_live': check_in_live,
            'check_in_open_at': check_in_open_at,
            'check_in_close_at': check_in_close_at,
            'is_live_phase': is_live_phase,
            'is_completed_phase': is_completed_phase,
            'is_paused_phase': is_paused_phase,
            'is_cancelled_phase': is_cancelled_phase,
        })


class SmartDraftSaveAPIView(LoginRequiredMixin, View):
    """P2-T07: Auto-save draft for smart registration (JSON API)."""

    def post(self, request, slug=None, tournament_slug=None):
        import json as _json
        actual_slug = slug or tournament_slug
        tournament = _visible_tournament(request, actual_slug)

        try:
            body = _json.loads(request.body)
        except (ValueError, TypeError):
            return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

        form_data = body.get('form_data', {})
        if not isinstance(form_data, dict):
            return JsonResponse({'success': False, 'error': 'form_data must be a dict'}, status=400)

        draft, created = RegistrationDraft.objects.get_or_create(
            user=request.user,
            tournament=tournament,
            defaults={
                'registration_number': f"DRF-{tournament.id}-{request.user.id}",
                'form_data': form_data,
                'expires_at': timezone.now() + timezone.timedelta(days=7),
            }
        )

        if not created:
            draft.form_data = form_data
            draft.expires_at = timezone.now() + timezone.timedelta(days=7)
            draft.save(update_fields=['form_data', 'expires_at', 'updated_at'])

        return JsonResponse({
            'success': True,
            'draft_uuid': str(draft.uuid),
            'saved_at': draft.last_saved_at.isoformat() if draft.last_saved_at else None,
        })


class SmartDraftGetAPIView(LoginRequiredMixin, View):
    """P2-T07: Retrieve saved draft for smart registration (JSON API)."""

    def get(self, request, slug=None, tournament_slug=None):
        actual_slug = slug or tournament_slug
        tournament = _visible_tournament(request, actual_slug)

        try:
            draft = RegistrationDraft.objects.get(
                user=request.user,
                tournament=tournament,
                submitted=False,
            )
        except RegistrationDraft.DoesNotExist:
            return JsonResponse({'success': True, 'draft': None})

        if draft.is_expired():
            draft.delete()
            return JsonResponse({'success': True, 'draft': None})

        return JsonResponse({
            'success': True,
            'draft': {
                'uuid': str(draft.uuid),
                'form_data': draft.form_data,
                'saved_at': draft.last_saved_at.isoformat() if draft.last_saved_at else None,
            },
        })

