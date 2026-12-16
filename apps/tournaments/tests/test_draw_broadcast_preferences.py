from apps.tournaments.consumers.group_draw_consumer import sanitize_broadcast_config


def test_organizer_broadcast_settings_are_public_and_bounded():
    assert sanitize_broadcast_config({
        "accent_color": "#D7B474", "background_url": "/media/banner.jpg",
        "audio": {"music": True, "voice": False, "musicVol": .25,
                  "voiceVol": .5, "lang": "bn", "rate": 1.1, "voiceName": "private"},
        "token": "private",
    }) == {"accent_color": "#D7B474", "background_url": "/media/banner.jpg",
           "audio": {"music": True, "voice": False, "musicVol": .25, "voiceVol": .5,
                     "lang": "bn", "rate": 1.1, "track": "ceremony"}}


def test_invalid_settings_do_not_escape_public_configuration():
    result = sanitize_broadcast_config({
        "accent_color": "red", "background_url": "javascript:alert(1)",
        "audio": {"music": "true", "voice": 1, "musicVol": 100,
                  "voiceVol": -1, "rate": float("nan"), "lang": "xx"},
    })
    assert result == sanitize_broadcast_config(None)
    assert "background_url" not in sanitize_broadcast_config({"background_url": "//external.test/file"})

def test_soundtracks_are_allowlisted():
    for track in ("ceremony", "arena", "ambient"):
        assert sanitize_broadcast_config({"audio": {"track": track}})["audio"]["track"] == track
    assert sanitize_broadcast_config({"audio": {"track": "external-url"}})["audio"]["track"] == "ceremony"
