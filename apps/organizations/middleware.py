"""Keep old organization page addresses working after a slug change."""
from django.http import HttpResponsePermanentRedirect


class OrgSlugRedirectMiddleware:
    """On a 404 under /orgs/<slug>/, redirect when <slug> is an organization's previous address."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code != 404 or request.method not in ('GET', 'HEAD') or not request.path.startswith('/orgs/'):
            return response
        parts = request.path.split('/')  # ['', 'orgs', '<slug>', ...]
        if len(parts) < 4 or not parts[2]:
            return response
        try:
            from apps.organizations.models.organization_profile import OrganizationProfile
            current = (OrganizationProfile.objects.filter(previous_slug=parts[2])
                       .values_list('organization__slug', flat=True).first())
        except Exception:
            return response
        if not current or current == parts[2]:
            return response
        parts[2] = current
        target = '/'.join(parts)
        if request.META.get('QUERY_STRING'):
            target += '?' + request.META['QUERY_STRING']
        return HttpResponsePermanentRedirect(target)
