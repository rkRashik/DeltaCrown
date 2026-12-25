"""
TOC API — Financial Operations (Payments Tab) Views.

Sprint 4: S4-B1 through S4-B11
Payment list, verify/reject/refund, bulk verify, revenue summary,
CSV export, prize pool, bounty CRUD, KYC endpoints.

All views inherit TOCBaseView for tournament lookup + permission check.
"""

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.cache_utils import bump_toc_scopes, toc_cache_key
from apps.tournaments.api.toc.payments_service import TOCPaymentsService
from apps.tournaments.api.toc.serializers import (
    BountyAssignInputSerializer,
    BountyCreateInputSerializer,
    BulkPaymentVerifyInputSerializer,
    KYCReviewInputSerializer,
    PaymentRefundInputSerializer,
    PaymentRejectInputSerializer,
)


# ── S4-B1: Payment List ──────────────────────────────────────────


class TournamentPaymentView(TOCBaseView):
    required_capabilities = ('approve_payments',)


class PaymentListView(TournamentPaymentView):
    """GET /api/toc/<slug>/payments/"""

    def get(self, request, slug):
        try:
            page = int(request.query_params.get("page", 1))
        except (TypeError, ValueError):
            page = 1
        page = max(1, page)

        try:
            page_size = int(request.query_params.get("page_size", TOCPaymentsService.PAGE_SIZE))
        except (TypeError, ValueError):
            page_size = TOCPaymentsService.PAGE_SIZE
        page_size = max(10, min(page_size, 100))

        status_filter = request.query_params.get("status")
        method_filter = request.query_params.get("method")
        search = request.query_params.get("search")
        ordering = request.query_params.get("ordering", "-submitted_at")

        cache_bucket = int(timezone.now().timestamp() // 8)
        query_sig = request.META.get('QUERY_STRING', '')
        cache_key = toc_cache_key('payments', self.tournament.id, cache_bucket, query_sig)
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        result = TOCPaymentsService.get_payment_list(
            self.tournament,
            page=page,
            page_size=page_size,
            status_filter=status_filter,
            method_filter=method_filter,
            search=search,
            ordering=ordering,
        )
        cache.set(cache_key, result, timeout=12)
        return Response(result)


# ── S4-B2: Verify Payment ────────────────────────────────────────


class PaymentVerifyView(TournamentPaymentView):
    """POST /api/toc/<slug>/payments/<pk>/verify/"""

    def post(self, request, slug, pk):
        try:
            result = TOCPaymentsService.verify_payment(
                self.tournament,
                payment_id=pk,
                verified_by=request.user,
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ── S4-B3: Reject Payment ────────────────────────────────────────


class PaymentRejectView(TournamentPaymentView):
    """POST /api/toc/<slug>/payments/<pk>/reject/"""

    def post(self, request, slug, pk):
        ser = PaymentRejectInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            result = TOCPaymentsService.reject_payment(
                self.tournament,
                payment_id=pk,
                rejected_by=request.user,
                reason=ser.validated_data.get("reason", ""),
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ── S4-B4: Refund Payment ────────────────────────────────────────


class PaymentRefundView(TournamentPaymentView):
    """POST /api/toc/<slug>/payments/<pk>/refund/"""

    def post(self, request, slug, pk):
        ser = PaymentRefundInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            result = TOCPaymentsService.refund_payment(
                self.tournament,
                payment_id=pk,
                refunded_by=request.user,
                reason=ser.validated_data.get("reason", ""),
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ── S4-B5: Bulk Verify ───────────────────────────────────────────


class PaymentBulkVerifyView(TournamentPaymentView):
    """POST /api/toc/<slug>/payments/bulk-verify/"""

    def post(self, request, slug):
        ser = BulkPaymentVerifyInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        result = TOCPaymentsService.bulk_verify_payments(
            self.tournament,
            payment_ids=ser.validated_data["ids"],
            verified_by=request.user,
        )
        bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
        return Response(result)


# ── S4-B6: Revenue Summary ───────────────────────────────────────


class PaymentSummaryView(TournamentPaymentView):
    """GET /api/toc/<slug>/payments/summary/"""

    def get(self, request, slug):
        cache_bucket = int(timezone.now().timestamp() // 10)
        cache_key = toc_cache_key('payments', self.tournament.id, 'summary', cache_bucket)
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        result = TOCPaymentsService.get_revenue_summary(self.tournament)
        cache.set(cache_key, result, timeout=15)
        return Response(result)


# ── S4-B7: CSV Export ─────────────────────────────────────────────


class PaymentExportView(TournamentPaymentView):
    """GET /api/toc/<slug>/payments/export/"""

    def get(self, request, slug):
        csv_data = TOCPaymentsService.export_payments_csv(self.tournament)
        response = HttpResponse(csv_data, content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="payments_{self.tournament.slug}.csv"'
        )
        return response


# ── S4-B8: Prize Pool ────────────────────────────────────────────


class PrizePoolView(TOCBaseView):
    """GET /api/toc/<slug>/prize-pool/"""

    def get(self, request, slug):
        cache_bucket = int(timezone.now().timestamp() // 10)
        cache_key = toc_cache_key('payments', self.tournament.id, 'prize_pool', cache_bucket)
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        result = TOCPaymentsService.get_prize_pool(self.tournament)
        cache.set(cache_key, result, timeout=15)
        return Response(result)


# ── S4-B9: Distribute Prizes ─────────────────────────────────────


class PrizeDistributeView(TOCBaseView):
    """POST /api/toc/<slug>/prize-pool/distribute/"""

    def post(self, request, slug):
        try:
            result = TOCPaymentsService.distribute_prizes(
                self.tournament,
                distributed_by=request.user,
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )


# ── S4-B10: Bounty CRUD ──────────────────────────────────────────


class BountyListCreateView(TOCBaseView):
    """
    GET  /api/toc/<slug>/bounties/     — List bounties
    POST /api/toc/<slug>/bounties/     — Create bounty
    """

    def get(self, request, slug):
        cache_bucket = int(timezone.now().timestamp() // 10)
        cache_key = toc_cache_key('payments', self.tournament.id, 'bounties', cache_bucket)
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        results = TOCPaymentsService.list_bounties(self.tournament)
        payload = {"results": results, "total": len(results)}
        cache.set(cache_key, payload, timeout=15)
        return Response(payload)

    def post(self, request, slug):
        ser = BountyCreateInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            result = TOCPaymentsService.create_bounty(
                self.tournament, **ser.validated_data
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'overview', 'analytics')
            return Response(result, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )


class BountyDetailView(TOCBaseView):
    """
    PATCH  /api/toc/<slug>/bounties/<bounty_id>/  — Update bounty
    DELETE /api/toc/<slug>/bounties/<bounty_id>/  — Delete bounty
    """

    def patch(self, request, slug, bounty_id):
        try:
            result = TOCPaymentsService.update_bounty(
                self.tournament, bounty_id=bounty_id, **request.data
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, slug, bounty_id):
        try:
            result = TOCPaymentsService.delete_bounty(self.tournament, bounty_id)
            bump_toc_scopes(self.tournament.id, 'payments', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )


class BountyAssignView(TOCBaseView):
    """POST /api/toc/<slug>/bounties/<bounty_id>/assign/"""

    def post(self, request, slug, bounty_id):
        ser = BountyAssignInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            result = TOCPaymentsService.assign_bounty(
                self.tournament,
                bounty_id=bounty_id,
                user_id=ser.validated_data.get("user_id"),
                registration_id=ser.validated_data.get("registration_id"),
                assigned_by=request.user,
                reason=ser.validated_data.get("reason", ""),
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ── S4-B11: KYC Endpoints ────────────────────────────────────────


class KYCListView(TOCBaseView):
    """GET /api/toc/<slug>/kyc/"""

    required_capabilities = ('approve_payments',)

    def get(self, request, slug):
        status_filter = request.query_params.get("status")
        cache_bucket = int(timezone.now().timestamp() // 10)
        cache_key = toc_cache_key('payments', self.tournament.id, 'kyc', cache_bucket, status_filter or '')
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        results = TOCPaymentsService.list_kyc_submissions(
            self.tournament, status_filter=status_filter
        )
        payload = {"results": results, "total": len(results)}
        cache.set(cache_key, payload, timeout=15)
        return Response(payload)


class KYCReviewView(TOCBaseView):
    """POST /api/toc/<slug>/kyc/<kyc_id>/review/"""

    def post(self, request, slug, kyc_id):
        ser = KYCReviewInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            result = TOCPaymentsService.review_kyc(
                self.tournament,
                kyc_id=kyc_id,
                action=ser.validated_data["action"],
                reviewer=request.user,
                reason=ser.validated_data.get("reason", ""),
            )
            bump_toc_scopes(self.tournament.id, 'payments', 'participants', 'overview', 'analytics')
            return Response(result)
        except ValidationError as e:
            return Response(
                {"error": str(e.message if hasattr(e, "message") else e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
