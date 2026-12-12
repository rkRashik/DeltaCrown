"""Small presentation helpers shared by the tournament templates."""
import pytest


@pytest.mark.parametrize('name,expected', [
    ('Striker FC', 'SF'), ('uat_player1', 'UP'), ('eFootball', 'EF'), ('Call of Duty: Mobile', 'CD'),
    ('Counter-Strike 2', 'CS'), ('review_aster', 'RA'), ('', '?'), ('X', 'X')])
def test_initials_filter_gives_readable_avatar_letters_never_an_ellipsis(name, expected):
    from apps.tournaments.templatetags.tournament_filters import initials
    assert initials(name) == expected and '…' not in initials(name)
