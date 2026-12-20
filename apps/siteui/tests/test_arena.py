import re

from django.test import TestCase

from apps.siteui.views import _rank_live, _to_arena_match_contract


class ArenaPageTests(TestCase):
    def test_page_has_one_main_landmark_and_the_scoreboard_hooks(self):
        html = self.client.get("/arena/").content.decode()
        self.assertEqual(len(re.findall(r"<main\b", html)), 1)
        for hook in ('id="arena-seg"', 'id="arena-games"', "data-tl-gopen", 'id="arena-days"', 'id="arena-air"', 'id="arena-player"'):
            self.assertIn(hook, html)

    def test_page_has_no_footer(self):
        html = self.client.get("/arena/").content.decode()
        self.assertNotIn("<footer", html)

    def test_feed_endpoint_returns_the_day_payload_even_when_empty(self):
        data = self.client.get("/arena/data/?date=2026-01-05").json()
        self.assertEqual(data["day"], "2026-01-05")
        for key in ("today", "days", "live", "groups", "streams", "media"):
            self.assertIn(key, data)
        self.assertEqual(data["groups"], [])

    def test_bad_date_falls_back_to_today(self):
        data = self.client.get("/arena/data/?date=nonsense").json()
        self.assertEqual(data["day"], data["today"])


class ArenaContractTests(TestCase):
    @staticmethod
    def raw(team_a="Amy", team_b="Bo", state="", **extra):
        return {"team_a": team_a, "team_b": team_b, "state": state, "game_slug": "valorant", "game_rgb": "255, 70, 84", "game_glyph": "gl-fps", **extra}

    def test_every_match_state_maps_to_one_of_four_looks(self):
        look = {s: _to_arena_match_contract(self.raw(state=s))["state"] for s in ("live", "pending_result", "completed", "forfeit", "scheduled", "check_in", "ready")}
        self.assertEqual(look, {"live": "live", "pending_result": "wait", "completed": "done", "forfeit": "done", "scheduled": "soon", "check_in": "soon", "ready": "soon"})

    def test_contract_carries_the_games_colour_mark_and_any_video(self):
        card = _to_arena_match_contract(self.raw(), {"embed": "https://x/embed", "raw": "https://x", "kind": "replay"})
        self.assertEqual((card["game_rgb"], card["game_glyph"]), ("255, 70, 84", "gl-fps"))
        self.assertEqual((card["media_embed"], card["media_kind"]), ("https://x/embed", "replay"))
        bare = _to_arena_match_contract({})
        self.assertEqual((bare["game_rgb"], bare["game_glyph"], bare["media_embed"]), ("226, 183, 97", "gl-pad", ""))

    def test_streamed_matches_between_known_teams_lead_the_on_air_row(self):
        matches = [self.raw("TBD", "Zed"), self.raw("Amy", "Bo"), self.raw("Cy", "Di", embed_url="https://x"), self.raw("Ed", "Fy", stream_url="https://y")]
        ordered = [m["team_a"] for m in sorted(matches, key=_rank_live)]
        self.assertEqual(ordered[:2], ["Cy", "Ed"])
        self.assertEqual(ordered[-1], "TBD")
