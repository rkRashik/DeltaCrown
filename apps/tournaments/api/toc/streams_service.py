"""Live streams: the organizer's channels, and which match is on which stream."""

import secrets

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from apps.tournaments.models import MatchCenterConfig
from apps.tournaments.models.match import Match
from apps.tournaments.models.tournament import Tournament

FINISHED = (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED)


def _clean_url(value) -> str:
    url = str(value or "").strip()
    try:
        URLValidator(schemes=["http", "https"])(url)
    except DjangoValidationError:
        raise ValidationError({"error": "Paste the full link, starting with https://"})
    return url


class TOCStreamsService:
    @staticmethod
    def get_streams_dashboard(tournament: Tournament) -> dict:
        from apps.tournaments.services.participant_identity import ParticipantIdentityService

        matches = list(Match.objects.filter(tournament=tournament, is_deleted=False).exclude(state__in=FINISHED)
                       .order_by("scheduled_time", "round_number", "match_number"))
        names = ParticipantIdentityService.names(tournament, [i for m in matches for i in (m.participant1_id, m.participant2_id)])
        return {
            "stations": (tournament.config or {}).get("streams", {}).get("stations", []),
            "matches": [
                {
                    "id": m.id, "round": m.round_number, "number": m.match_number, "state": m.state,
                    "p1": names.get(m.participant1_id) or m.participant1_name or "TBD",
                    "p2": names.get(m.participant2_id) or m.participant2_name or "TBD",
                    "time": m.scheduled_time, "stream_url": m.stream_url or "",
                }
                for m in matches
            ],
        }

    @staticmethod
    def _save_stations(tournament: Tournament, change) -> dict:
        config = tournament.config or {}
        streams = config.setdefault("streams", {})
        streams["stations"] = change(list(streams.get("stations", [])))
        tournament.config = config
        tournament.save(update_fields=["config"])
        return {"stations": streams["stations"]}

    @classmethod
    def save_station(cls, tournament: Tournament, data: dict, station_id: str = "") -> dict:
        """Add a channel, or change the one with this id."""
        name = str(data.get("name") or "").strip()[:80]
        if not name:
            raise ValidationError({"error": "Give the channel a name."})
        values = {"name": name, "url": _clean_url(data.get("url"))}

        def change(stations):
            if not station_id:
                return stations + [{"id": f"station-{secrets.token_hex(4)}", **values}]
            if not any(s["id"] == station_id for s in stations):
                raise ValidationError({"error": "That channel was already removed."})
            return [{**s, **values} if s["id"] == station_id else s for s in stations]
        return cls._save_stations(tournament, change)

    @classmethod
    def delete_station(cls, tournament: Tournament, station_id: str) -> dict:
        return cls._save_stations(tournament, lambda stations: [s for s in stations if s["id"] != station_id])

    @staticmethod
    def assign_stream(tournament: Tournament, match_id, stream_url: str) -> dict:
        """Put a match on a stream. An empty link takes it off."""
        match = get_object_or_404(Match, id=match_id, tournament=tournament)
        match.stream_url = _clean_url(stream_url) if stream_url else ""
        match.save(update_fields=["stream_url"])
        # A link saved in the old "Match page" screen wins on the match page, so the new choice replaces it.
        page = MatchCenterConfig.objects.filter(tournament=tournament).first()
        old = page and page.match_overrides.get(str(match.id))
        if old and old.pop("stream_url", None):
            page.save(update_fields=["match_overrides"])
        return {"match_id": match.id, "stream_url": match.stream_url}
