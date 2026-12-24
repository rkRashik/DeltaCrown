from unittest import mock

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.http import HttpResponse
from django.middleware.csrf import _unmask_cipher_token, get_token
from django.test import RequestFactory, SimpleTestCase

from apps.common.public_cache import anon_page_cache

CALLS = []


@anon_page_cache(30)
def page(request):
    CALLS.append(1)
    return HttpResponse(f'<script nonce="{request.csp_nonce}"></script><meta content="{get_token(request)}">'
                        f'<p>{"x" * 64}</p>')


def _request(nonce, **cookies):
    request = RequestFactory().get("/t/")
    request.COOKIES.update(cookies)
    request.csp_nonce = nonce
    request.user = AnonymousUser()
    return request


@mock.patch.dict('os.environ', {'OWNLOBBY_ANON_PAGE_CACHE': '1'})
class AnonPageCacheTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        CALLS.clear()

    def test_second_visitor_gets_a_copy_with_their_own_nonce_and_token(self):
        page(_request("first-nonce"))
        second = _request("second-nonce")
        body = page(second).content.decode()
        self.assertEqual(len(CALLS), 1)
        self.assertIn('nonce="second-nonce"', body)
        self.assertNotIn("first-nonce", body)
        token = body.split('<meta content="')[1][:64]
        self.assertEqual(_unmask_cipher_token(token), second.META["CSRF_COOKIE"])
        self.assertIn("x" * 64, body)  # other 64-character text is left alone

    def test_visitors_with_a_session_always_get_a_fresh_page(self):
        page(_request("a"))
        page(_request("b", **{settings.SESSION_COOKIE_NAME: "abc"}))
        self.assertEqual(len(CALLS), 2)
