"""TOC live streams: GET streams/, POST streams/stations/, PUT|DELETE streams/stations/<id>/, POST streams/assign/."""

from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.streams_service import TOCStreamsService


class StreamsDashboardView(TOCBaseView):
    def get(self, request, slug):
        return Response(TOCStreamsService.get_streams_dashboard(self.tournament))


class StreamsStationView(TOCBaseView):
    def post(self, request, slug):
        return Response(TOCStreamsService.save_station(self.tournament, request.data), status=status.HTTP_201_CREATED)


class StreamsStationDetailView(TOCBaseView):
    def put(self, request, slug, pk):
        return Response(TOCStreamsService.save_station(self.tournament, request.data, pk))

    def delete(self, request, slug, pk):
        return Response(TOCStreamsService.delete_station(self.tournament, pk))


class StreamsAssignView(TOCBaseView):
    def post(self, request, slug):
        return Response(TOCStreamsService.assign_stream(
            self.tournament, request.data.get("match_id"), request.data.get("stream_url"),
        ))
