"""Shared desktop/mobile homepage copy derived from public state, without I/O."""

UNIVERSAL_HEADLINE = ("Find tournaments.", "Build your team.", "Compete your way.")
CONTEXT_HEADLINES = {
    "onboarding": ("Set up your profile.", "Choose your games.", "Make your next move."),
    "pending_action": ("Your next action.", "Your competition.", "Keep it moving."),
    "active_match": ("Your match awaits.", "Check your schedule.", "Compete your way."),
    "registered": ("Your tournament.", "Your next update.", "Stay match ready."),
    "organizer": ("Build the bracket.", "Guide the event.", "Run your tournament."),
    "operations": ("Your next challenge.", "Your progress.", "Your next level."),
    "no_team": ("Find your next event.", "Meet your teammates.", "Compete your way."),
    "team_manager": ("Your team. Your call.", "Manage your roster.", "Plan the next match."),
    "team_ready": ("Your team is here.", "Find your next event.", "Compete together."),
    "default": ("Welcome to your lobby.", "Find your next event.", "Compete your way."),
}


def get_homepage_presentation(stats, hero):
    count = stats.get('games_count', 0)
    open_count = stats.get('registration_open', 0)
    live_count = stats.get('tournaments_live', 0)
    if open_count:
        status = f'{open_count} tournament{"s" if open_count != 1 else ""} accepting entries'
    elif live_count:
        status = 'Tournaments live · registration currently closed'
    else:
        status = 'Explore teams and games · no open registrations'
    games_label = f'{count} supported game{"s" if count != 1 else ""}' if count else 'Explore supported games'
    summary = (
        'Find your next tournament, build your team, and grow your competitive record'
        + (f' across {count} games, mobile to PC.' if count else ', mobile to PC.')
    )
    return {
        'universal_headline': UNIVERSAL_HEADLINE,
        'contextual_headline': CONTEXT_HEADLINES.get(hero.get('mode'), ()),
        'games_count': count,
        'games_label': games_label,
        'status': status,
        'has_open_registration': bool(open_count),
        'summary': hero.get('subcopy') if hero.get('mode') != 'guest' else summary,
        'primary_url': hero['primary_cta_url'],
        'primary_label': hero['primary_cta_label'],
        'secondary_url': '/tournaments/' if hero.get('mode') == 'guest' and not open_count else hero['secondary_cta_url'],
        'secondary_label': 'Browse tournaments' if hero.get('mode') == 'guest' and not open_count else hero['secondary_cta_label'],
    }


def tournament_presentation(status, registration_end, now, full=False, registration_start=None):
    entry_window_open = status in ('registration_open', 'published') and (
        (registration_start is None or registration_start <= now) and
        (registration_end is None or registration_end > now)
    )
    entry_window_open = entry_window_open and (status != 'published' or registration_start is not None)
    can_register = entry_window_open and not full
    if status == 'live':
        label = 'Live now'
    elif can_register:
        label = 'Registration open'
    elif entry_window_open:
        label = 'Entries full'
    elif status == 'published' or (status == 'registration_open' and registration_start and registration_start > now):
        label = 'Upcoming'
    elif status == 'completed':
        label = 'Completed'
    else:
        label = 'Registration closed'
    return {
        'can_register': can_register,
        'entry_window_open': entry_window_open,
        'status_label': label,
        'cta_label': 'Join tournament' if can_register else 'View tournament',
    }


def featured_tournament_action(featured, user):
    """Resolve viewer actions after the shared homepage data has been read from cache."""
    from django.conf import settings
    from django.contrib.auth.views import redirect_to_login
    from django.urls import reverse

    from apps.tournaments.models import Registration, Tournament
    from apps.tournaments.services.eligibility_service import RegistrationEligibilityService

    detail_url = featured['view_url']
    if not user.is_authenticated:
        if featured['entry_window_open']:
            return 'Sign in to register', redirect_to_login(detail_url, settings.LOGIN_URL).url
        return 'View tournament', detail_url

    tournament = Tournament.objects.filter(pk=featured['id']).first()
    if tournament is None:
        return 'View tournament', detail_url
    eligibility = RegistrationEligibilityService.check_eligibility(tournament, user)
    registration = eligibility['registration']
    labels = {
        Registration.CONFIRMED: 'Open Tournament Hub',
        Registration.AUTO_APPROVED: 'Open Tournament Hub',
        Registration.WAITLISTED: 'View waitlist status',
        Registration.PENDING: 'View registration status',
        Registration.PAYMENT_SUBMITTED: 'View registration status',
        Registration.NEEDS_REVIEW: 'View registration status',
    }
    if registration and registration.status in labels:
        return labels[registration.status], reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug})
    if tournament.organizer_id == user.pk:
        return 'Manage tournament', reverse('toc:hub', kwargs={'slug': tournament.slug})
    if eligibility['can_register'] or eligibility['status'] == 'completed':
        return eligibility['action_label'], eligibility['action_url']
    return 'View tournament', detail_url
