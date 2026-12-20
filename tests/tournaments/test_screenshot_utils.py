"""Unit tests for Gemini Vision REST OCR in ``screenshot_utils``."""

from __future__ import annotations

import base64
import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from apps.tournaments.services.screenshot_utils import (
    ScreenshotConfigError,
    ScreenshotExtractionError,
    call_gemini_vision_json,
    get_gemini_model_name,
)
from apps.tournaments.services.sports_screenshot_service import (
    extract_score_via_gemini,
)


def _mock_response(status_code: int = 200, json_data=None, json_exc: Exception | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    if json_exc is not None:
        resp.json.side_effect = json_exc
    else:
        resp.json.return_value = json_data
    return resp


class TestGeminiModelName:
    def test_defaults_to_gemini_2_5_flash(self, monkeypatch):
        monkeypatch.delenv("GEMINI_MODEL", raising=False)
        assert get_gemini_model_name() == "gemini-2.5-flash"

    def test_strips_models_prefix_and_whitespace(self, monkeypatch):
        monkeypatch.setenv("GEMINI_MODEL", "  models/gemini-2.5-flash-lite  ")
        assert get_gemini_model_name() == "gemini-2.5-flash-lite"

    def test_blank_env_falls_back_to_default(self, monkeypatch):
        monkeypatch.setenv("GEMINI_MODEL", "   ")
        assert get_gemini_model_name() == "gemini-2.5-flash"


class TestCallGeminiVisionJson:
    def test_missing_api_key_raises_config_error(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        with pytest.raises(ScreenshotConfigError) as exc_info:
            call_gemini_vision_json("prompt", b"img", "image/jpeg")
        assert exc_info.value.code == "missing_env"

    def test_rest_request_payload_and_json_parse(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")

        expected = {
            "home_team": "undaterafi2",
            "home_score": 1,
            "away_team": "tayeb-islam",
            "away_score": 2,
        }
        fake_resp = _mock_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "thinking...", "thought": True},
                                {"text": json.dumps(expected)},
                            ]
                        }
                    }
                ]
            },
        )

        with patch("requests.post", return_value=fake_resp) as mock_post:
            result = call_gemini_vision_json("read score", b"\x89PNG\r\n", "image/png")

        assert result == expected
        mock_post.assert_called_once()
        url = mock_post.call_args.args[0]
        kwargs = mock_post.call_args.kwargs
        assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
        assert kwargs["headers"]["x-goog-api-key"] == "test-key-123"
        assert "test-key-123" not in url
        parts = kwargs["json"]["contents"][0]["parts"]
        assert parts[0] == {"text": "read score"}
        assert parts[1]["inline_data"]["mime_type"] == "image/png"
        assert parts[1]["inline_data"]["data"] == base64.b64encode(b"\x89PNG\r\n").decode("ascii")

    def test_strips_markdown_json_fences(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        fake_resp = _mock_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "```json\n{\"ok\": true}\n```"},
                            ]
                        }
                    }
                ]
            },
        )
        with patch("requests.post", return_value=fake_resp):
            assert call_gemini_vision_json("p", b"img", "image/jpeg") == {"ok": True}

    def test_http_error_surfaces_api_message(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        fake_resp = _mock_response(
            404,
            {"error": {"message": "Model not found"}},
        )
        with patch("requests.post", return_value=fake_resp):
            with pytest.raises(ScreenshotExtractionError) as exc_info:
                call_gemini_vision_json("p", b"img", "image/jpeg")
        assert exc_info.value.code == "gemini_call_failed"
        assert "Model not found" in str(exc_info.value)

    def test_network_error_raises_extraction_error(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        with patch("requests.post", side_effect=requests.Timeout("timed out")):
            with pytest.raises(ScreenshotExtractionError) as exc_info:
                call_gemini_vision_json("p", b"img", "image/jpeg")
        assert exc_info.value.code == "gemini_call_failed"

    def test_empty_candidates_raises_extraction_error(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        fake_resp = _mock_response(200, {"candidates": []})
        with patch("requests.post", return_value=fake_resp):
            with pytest.raises(ScreenshotExtractionError) as exc_info:
                call_gemini_vision_json("p", b"img", "image/jpeg")
        assert exc_info.value.code == "empty_response"

    def test_sports_extraction_maps_participants_without_sdk(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        fake_resp = _mock_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "home_team": "tayeb-islam",
                                            "home_score": 2,
                                            "away_team": "undaterafi2",
                                            "away_score": 1,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )
        with patch("requests.post", return_value=fake_resp):
            parsed = extract_score_via_gemini(
                b"fake-jpg",
                "image/jpeg",
                participant1_name="undaterafi2",
                participant2_name="tayeb-islam",
                game_name="eFootball",
            )
        assert parsed["participant1_score"] == 1
        assert parsed["participant2_score"] == 2
        assert parsed["mapping_confidence"] == "high"
        assert parsed["mapping_direction"] == "swapped"

    def test_sports_extraction_parses_football_stats_and_unmatched_names(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
        fake_resp = _mock_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "home_team": "Hunt FC",
                                            "home_score": 6,
                                            "away_team": "Let-Me-Cook",
                                            "away_score": 4,
                                            "has_penalties": False,
                                            "home_stats": {
                                                "penalties": None,
                                                "possession_pct": "60%",
                                                "shots": 17,
                                                "shots_on_target": 12,
                                                "passes_attempted": 161,
                                                "passes_completed": 130,
                                                "pass_accuracy_pct": None,
                                            },
                                            "away_stats": {
                                                "penalties": None,
                                                "possession_pct": "40%",
                                                "shots": 8,
                                                "shots_on_target": 6,
                                                "passes_attempted": 141,
                                                "passes_completed": 101,
                                                "pass_accuracy_pct": None,
                                            },
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )
        with patch("requests.post", return_value=fake_resp):
            parsed = extract_score_via_gemini(
                b"fake-jpg",
                "image/jpeg",
                participant1_name="Abrar Jahin Prantik",
                participant2_name="mohammadshijan25",
                game_name="eFootball",
            )
        assert parsed["home_team"] == "Hunt FC"
        assert parsed["home_score"] == 6
        assert parsed["away_team"] == "Let-Me-Cook"
        assert parsed["away_score"] == 4
        assert parsed["mapping_confidence"] == "none"
        assert parsed["mapping_direction"] == "unknown"
        assert parsed["participant1_score"] is None
        assert parsed["participant2_score"] is None
        assert parsed["home_stats"] == {
            "possession_pct": 60,
            "shots": 17,
            "shots_on_target": 12,
            "passes_attempted": 161,
            "passes_completed": 130,
            "pass_accuracy_pct": 81,
        }
        assert parsed["away_stats"] == {
            "possession_pct": 40,
            "shots": 8,
            "shots_on_target": 6,
            "passes_attempted": 141,
            "passes_completed": 101,
            "pass_accuracy_pct": 72,
        }
