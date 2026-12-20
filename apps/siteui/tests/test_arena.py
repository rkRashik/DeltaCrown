import re

from django.test import TestCase

from apps.siteui.views import _arena_stage, _to_arena_match_contract


class ArenaPageTests(TestCase):
    def test_page_has_one_main_landmark_and_game_picker(self):
        html = self.client.get("/arena/").content.decode()
        self.assertEqual(len(re.findall(r"<main\b", html)), 1)
        for hook in ('id="arena-tabs"', 'id="arena-games"', 'data-tl-gopen', 'id="arena-stage"'):
            self.assertIn(hook, html)

    def test_phone_footer_is_dropped(self):
        self.assertIn("data-no-phone", self.client.get("/arena/").content.decode())


class ArenaStageTests(TestCase):
    @staticmethod
    def live(team_a, team_b, stream=""):
        return {"team_a": team_a, "team_b": team_b, "stream_url": stream, "game_slug": "valorant", "game_rgb": "255, 70, 84", "game_glyph": "gl-fps"}

    def test_streamed_matches_with_known_teams_lead_and_stage_is_capped(self):
        matches = [self.live("TBD", "Zed"), self.live("Amy", "Bo"), self.live("Cy", "Di", "https://twitch.tv/x"), self.live("Ed", "Fy"), self.live("Gu", "Hi")]
        stage = _arena_stage(matches)
        self.assertEqual(len(stage), 4)
        self.assertEqual(stage[0]["team_a"], "Cy")
        self.assertNotIn("TBD", [m["team_a"] for m in stage])

    def test_contract_carries_the_games_colour_and_mark(self):
        card = _to_arena_match_contract(self.live("Amy", "Bo"))
        self.assertEqual(card["game_rgb"], "255, 70, 84")
        self.assertEqual(card["game_glyph"], "gl-fps")
        bare = _to_arena_match_contract({})
        self.assertEqual((bare["game_rgb"], bare["game_glyph"]), ("226, 183, 97", "gl-pad"))
