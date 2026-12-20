from apps.tournaments.consumers.group_draw_consumer import (
    redact_for_public,
    sanitize_broadcast_config,
)


def test_organizer_broadcast_settings_are_public_and_bounded():
    assert sanitize_broadcast_config({
        "accent_color": "#D7B474", "background_url": "/media/banner.jpg", "reveal_delay_s": 5,
        "audio": {"music": True, "voice": False, "sfx": True, "musicVol": .25,
                  "voiceVol": .5, "lang": "bn", "rate": 1.1, "voiceStyle": "esports", "voiceName": "private"},
        "token": "private",
    }) == {"accent_color": "#D7B474", "background_url": "/media/banner.jpg", "reveal_delay_s": 5,
           "audio": {"music": True, "voice": False, "sfx": True, "musicVol": .25, "voiceVol": .5,
                     "lang": "bn", "rate": 1.1, "track": "championship", "voiceStyle": "esports"}}


def test_invalid_settings_do_not_escape_public_configuration():
    result = sanitize_broadcast_config({
        "accent_color": "red", "background_url": "javascript:alert(1)",
        "audio": {"music": "true", "voice": 1, "musicVol": 100,
                  "voiceVol": -1, "rate": float("nan"), "lang": "xx", "voiceStyle": "unknown"},
    })
    assert result == sanitize_broadcast_config(None)
    assert "background_url" not in sanitize_broadcast_config({"background_url": "//external.test/file"})


def test_soundtracks_and_legacy_aliases_are_allowlisted():
    for track in ("championship", "arena", "suspense"):
        assert sanitize_broadcast_config({"audio": {"track": track}})["audio"]["track"] == track
    assert sanitize_broadcast_config({"audio": {"track": "ceremony"}})["audio"]["track"] == "championship"
    assert sanitize_broadcast_config({"audio": {"track": "ambient"}})["audio"]["track"] == "suspense"
    assert sanitize_broadcast_config({"audio": {"track": "external-url"}})["audio"]["track"] == "championship"


def test_public_redaction_strips_internal_ids_and_preserves_registration_id():
    payload = {
        "type": "player_drawn",
        "organizer_id": 1,
        "player": {
            "user_id": 42,
            "registration_id": 107,
            "organization_id": 9,
            "display_name": "Rafi Ahmed",
        },
    }
    redacted = redact_for_public(payload)
    assert "organizer_id" not in redacted
    assert "user_id" not in redacted["player"]
    assert "organization_id" not in redacted["player"]
    assert redacted["player"]["registration_id"] == 107
    assert redacted["player"]["display_name"] == "Rafi Ahmed"
