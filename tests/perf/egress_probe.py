"""EGR-01 synthetic egress probe (local only, rolled back, never touches a hosted DB).

Run (guarded local PG on ops/docker-compose.test.yml):
  DJANGO_SETTINGS_MODULE=deltacrown.settings_media_qa DATABASE_URL_TEST=postgresql://dcadmin:dcpass123@127.0.0.1:5433/ownlobby_test \
  python -m pytest tests/perf/egress_probe.py -o python_files=egress_probe.py -s --create-db -p no:cacheprovider

Per request it prints: SQL queries, duplicate queries, rows fetched, estimated DB payload bytes (sum of the text
form of every fetched value: an estimate of pooler bytes, not wire bytes), HTTP body bytes, gzip(6) body bytes,
whether the response is compressed and its Cache-Control. Synthetic data only.
"""
import gzip
import io
import json
import re
import time
from collections import Counter
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.backends import utils as dbutils
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from PIL import Image

from apps.tournaments.models import Game, Match, Registration, Tournament
from apps.user_profile.models import UserProfile

User = get_user_model()
N_PLAYERS = 24


class _Meter:
    rows = 0
    bytes = 0
    cur = ""
    per = Counter()

    @classmethod
    def reset(cls):
        cls.rows = cls.bytes = 0
        cls.per = Counter()

    @classmethod
    def add(cls, rows):
        for r in rows:
            cls.rows += 1
            n = sum(len(v if isinstance(v, (str, bytes)) else str(v)) for v in r)
            cls.bytes += n
            cls.per[cls.cur] += n


def _track(execute, sql, params, many, context):
    _Meter.cur = re.sub(r"\s+", " ", re.sub(r"\d+", "N", sql))[:110]
    return execute(sql, params, many, context)


def _patched(name):
    orig = getattr(dbutils.CursorWrapper, name, None)

    def wrapper(self, *a, **k):
        out = orig(self, *a, **k) if orig else getattr(self.cursor, name)(*a, **k)
        if name == "fetchone":
            if out is not None:
                _Meter.add([out])
        elif out:
            _Meter.add(out)
        return out
    return wrapper


def _noisy_jpeg(side, quality=88):
    import os
    raw = os.urandom(side * side * 3)
    img = Image.frombytes("RGB", (side, side), raw).resize((side, side))
    # blend noise with a gradient so the JPEG is a plausible phone-photo size (~100-250 KB), not pathological
    grad = Image.linear_gradient("L").resize((side, side)).convert("RGB")
    img = Image.blend(img, grad, 0.5)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


class EgressProbe(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.organizer = User.objects.create_user("egr-org", "egr-org@example.test", "pw-12345-x", is_staff=True)
        UserProfile.objects.get_or_create(user=cls.organizer)
        game = Game.objects.create(name="Egress Game", slug="egress-game")
        cls.t = Tournament.objects.create(
            name="Egress Cup", slug="egress-cup", game=game, organizer=cls.organizer, status=Tournament.LIVE,
            participation_type=Tournament.SOLO, max_participants=32, min_participants=2,
            registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=1),
            tournament_start=now - timedelta(hours=2), tournament_end=now + timedelta(days=1),
            published_at=now - timedelta(days=4),
        )
        cls.users, cls.regs = [], []
        photo = _noisy_jpeg(1024)
        for i in range(N_PLAYERS):
            u = User.objects.create_user(f"egr-p{i}", f"egr-p{i}@example.test", "pw-12345-x")
            prof, _ = UserProfile.objects.get_or_create(user=u)
            prof.avatar.save(f"a{i}.jpg", SimpleUploadedFile(f"a{i}.jpg", photo, "image/jpeg"), save=True)
            cls.users.append(u)
            cls.regs.append(Registration.objects.create(
                tournament=cls.t, user=u, status=Registration.CONFIRMED, registration_data={"game_id": f"p{i}"}))
        cls.matches = []
        for n in range(N_PLAYERS // 2):
            cls.matches.append(Match.objects.create(
                tournament=cls.t, round_number=1, match_number=n + 1,
                participant1_id=cls.users[2 * n].pk, participant2_id=cls.users[2 * n + 1].pk,
                state=Match.SCHEDULED, scheduled_time=now + timedelta(minutes=30 + n)))

    def setUp(self):
        cache.clear()
        self.rows = []
        for n in ("fetchone", "fetchmany", "fetchall"):
            p = mock.patch.object(dbutils.CursorWrapper, n, _patched(n), create=True)
            p.start()
            self.addCleanup(p.stop)

    def hit(self, label, url, client=None, repeat=1, headers=None, who="anon"):
        c = client or self.client
        out = None
        for i in range(repeat):
            _Meter.reset()
            t0 = time.perf_counter()
            with CaptureQueriesContext(connection) as ctx, connection.execute_wrapper(_track):
                r = c.get(url, **(headers or {}))
            ms = round((time.perf_counter() - t0) * 1000)
            body = b"".join(r.streaming_content) if getattr(r, "streaming", False) else r.content
            sqls = [re.sub(r"\d+", "N", q["sql"])[:200] for q in ctx.captured_queries]
            dup = sum(v - 1 for v in Counter(sqls).values() if v > 1)
            out = dict(label=label, who=who, url=url, status=r.status_code, queries=len(sqls), dup=dup,
                       rows=_Meter.rows, db_bytes=_Meter.bytes, body=len(body),
                       gzip=len(gzip.compress(body, 6)) if body else 0,
                       enc=r.get("Content-Encoding", "-"), cc=r.get("Cache-Control", "-"),
                       etag=bool(r.get("ETag")), type=r.get("Content-Type", "-").split(";")[0],
                       top=[(k, v) for k, v in _Meter.per.most_common(3)], ms=ms)
        self.rows.append(out)
        return out

    def test_probe(self):
        slug, t = self.t.slug, self.t
        p0, p1 = self.users[0], self.users[1]
        part, org = self.client_class(), self.client_class()
        part.force_login(p0)
        org.force_login(self.organizer)
        m = self.matches[0]
        from django.contrib.sessions.models import Session
        self.rows.append(dict(label="session row bytes (player/org)", n=[len(x.session_data) for x in Session.objects.all()]))

        # --- pages
        self.hit("Home (anon)", "/")
        self.hit("Tournament list (anon)", "/tournaments/")
        self.hit("Detail (anon)", f"/tournaments/{slug}/")
        self.hit("Detail state poll (anon)", f"/tournaments/{slug}/state/")
        self.hit("Leaderboard (anon)", f"/tournaments/{slug}/leaderboard/")
        self.hit("Detail (player)", f"/tournaments/{slug}/", part, who="player")
        self.hit("Hub shell (player)", f"/tournaments/{slug}/hub/", part, who="player")
        for api in ("state", "announcements", "matches", "standings", "bracket", "participants", "roster",
                    "squad", "resources", "unified"):
            self.hit(f"Hub API {api}", f"/tournaments/{slug}/hub/api/{api}/", part, who="player")
        self.hit("Match room (player)", f"/tournaments/{slug}/matches/{m.pk}/room/", part, who="player")
        self.hit("Match center (anon)", f"/tournaments/{slug}/matches/{m.pk}/")
        self.hit("Match center state poll", f"/tournaments/{slug}/matches/{m.pk}/state/")
        self.hit("Notif unread-count", "/notifications/api/unread-count/", part, who="player")
        self.hit("Notif nav-preview", "/notifications/api/nav-preview/", part, who="player")
        self.hit("TOC shell (organizer)", f"/toc/{slug}/", org, who="org")
        for api in ("overview", "participants", "matches", "payments", "brackets", "stats", "standings"):
            self.hit(f"TOC API {api}", f"/api/toc/{slug}/{api}/", org, who="org")

        # --- media: governed original / derivative, 200 vs 304
        prof = UserProfile.objects.get(user=p0)
        from apps.common.media import derivatives
        orig_url = f"/files/user_profile.userprofile/avatar/{prof.pk}/"
        self.hit("Avatar original (anon)", orig_url)
        self.hit("Avatar original (player)", orig_url, part, who="player")
        with override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=True):
            for f in ("avatar",):
                try:
                    derivatives.generate_for_instance(prof, [f])
                except Exception as exc:  # report, do not fail the probe
                    self.rows.append(dict(label=f"derivative generate failed: {exc!r}"[:150]))
            prof.refresh_from_db()
            sizes = {}
            for v in derivatives.VARIANTS:
                u = derivatives.variant_url(prof.avatar, v)
                if not u:
                    continue
                r = self.hit(f"Avatar derivative {v} (anon)", u)
                sizes[v] = r["body"]
                if v == "icon":
                    etag = f'"{derivatives.version(prof.avatar.name)}-icon"'
                    self.hit("Avatar derivative icon 304 (anon)", u, headers={"HTTP_IF_NONE_MATCH": etag})
        # --- page weight: media URLs referenced by the HTML, derivatives flag off (current default) vs on
        for flag in (False, True):
            if flag:  # generate every avatar derivative once, as the explicit backfill command would
                with override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=True):
                    for pr in UserProfile.objects.filter(user__in=self.users):
                        derivatives.generate_for_instance(pr, ["avatar"])
            with override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=flag):
                for label, url, c in (("Detail", f"/tournaments/{slug}/", part), ("Hub", f"/tournaments/{slug}/hub/", part),
                                      ("Home", "/", self.client)):
                    html = c.get(url).content.decode("utf8", "ignore")
                    media = re.findall(r'(?:src|href|data-[\w-]+)="([^"]*?/files/[^"]+)"', html)
                    kinds = Counter("derived/" + u.split("/")[-3] if "/derived/" in u else "original" for u in set(media))
                    self.rows.append(dict(label=f"{label} flag={flag}: /files/ refs", n=len(media), uniq=len(set(media)),
                                          kinds=dict(kinds)))
                    self.rows.append(dict(label=f"{label} flag={flag}: data: URIs", n=html.count("data:image")))
                    # cold browser: fetch every unique media URL once, as a new visitor would
                    total_b, total_q, t0 = 0, 0, time.perf_counter()
                    for u in sorted(set(media)):
                        with CaptureQueriesContext(connection) as q:
                            resp = c.get(u, follow=True)
                        total_b += len(b"".join(resp.streaming_content) if getattr(resp, "streaming", False) else resp.content)
                        total_q += len(q)
                    if media:
                        self.rows.append(dict(label=f"{label} flag={flag}: cold media fetch", requests=len(set(media)),
                                              bytes=total_b, queries=total_q, ms=round((time.perf_counter() - t0) * 1000)))

        self._report()

    def _report(self):
        print("\n==EGR01-BEGIN==")
        for r in self.rows:
            print(json.dumps(r, sort_keys=True))
        print("==EGR01-END==")
