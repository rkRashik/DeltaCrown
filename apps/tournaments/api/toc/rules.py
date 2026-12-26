"""TOC Rules: the text, PDF and terms players read on the event page, in the hub and when they sign up.

GET rules/  PUT rules/ {rules_text, terms_and_conditions, require_terms_acceptance}
PDF files go through settings/upload/.
"""

from html import escape

from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.settings import TOCConfigurationView
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.services.rich_text import render_rich_text

FIELDS = ("rules_text", "terms_and_conditions", "require_terms_acceptance")


def _unseen_notes(tournament):
    """Text typed in the old version of this screen, which no player page ever showed."""
    saved = (tournament.config or {}).get("rules_info") or {}
    parts = [(item.get("title"), render_rich_text(item.get("content", ""))) for item in saved.get("sections") or [] if item.get("content")]
    parts += [(item.get("question"), f"<p>{escape(item.get('answer') or '')}</p>") for item in saved.get("faq") or [] if item.get("answer")]
    return "".join(f"<h3>{escape(title or '')}</h3>{body}" for title, body in parts)


class RulesView(TOCConfigurationView):
    def get(self, request, slug):
        event = self.tournament
        return Response({
            "rules_text": event.rules_text or "",
            "rules_html": render_rich_text(event.rules_text),
            "rules_pdf": event.rules_pdf.url if event.rules_pdf else "",
            "terms_and_conditions": event.terms_and_conditions or "",
            "terms_pdf": event.terms_pdf.url if event.terms_pdf else "",
            "require_terms_acceptance": event.require_terms_acceptance,
            "unseen_notes": _unseen_notes(event),
        })

    def put(self, request, slug):
        result = TOCSettingsService.update_settings(self.tournament, {key: request.data[key] for key in FIELDS if key in request.data})
        if result.get("error"):
            return Response(result, status=status.HTTP_400_BAD_REQUEST)
        return self.get(request, slug)
