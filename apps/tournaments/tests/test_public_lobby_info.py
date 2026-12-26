from apps.tournaments.services.match_lobby_service import public_lobby_info, split_notes


def test_auto_generated_code_is_blanked():
    info = {"lobby_code": "URAD040077E1D", "code": "URAD040077E1D", "auto_created": True, "password": "x"}
    shown = public_lobby_info(info)
    assert shown["lobby_code"] == "" and shown["code"] == "" and shown["password"] == "x"
    assert info["lobby_code"] == "URAD040077E1D"  # stored data untouched


def test_host_entered_number_is_kept():
    assert public_lobby_info({"lobby_code": "483920", "auto_created": True})["lobby_code"] == "483920"
    assert public_lobby_info({"lobby_code": "URAD040077E1D", "auto_created": False})["lobby_code"] == "URAD040077E1D"


def test_players_get_the_room_note_and_never_the_organizers_notes():
    private = {"text": "Player 1 was warned", "created_at": "2026-12-26T10:00:00Z"}
    old = {"notes": [private], "password": "x"}
    assert public_lobby_info(old) == {"notes": "", "password": "x"}
    assert old["notes"] == [private]  # stored data untouched

    both = {"notes": "Join on time", "staff_notes": [private]}
    assert public_lobby_info(both) == {"notes": "Join on time"}
    assert split_notes({"notes": [private], "staff_notes": [private]}) == {"notes": "", "staff_notes": [private, private]}
