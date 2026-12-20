"""Round-8 polish: Drive highlights, the full football stat rows, third place from the semi-finalists, rule steps."""
from apps.tournaments.views import detail_page, live
from apps.user_profile.services.url_validator import validate_highlight_url

DRIVE = 'https://drive.google.com/file/d/1I1tBh-qRv80lNPIU6isZvzL_Uv8O8JHm/view?usp=sharing'


def test_google_drive_video_embeds_as_a_preview():
    res = validate_highlight_url(DRIVE)
    assert res['valid'] and res['platform'] == 'drive'
    assert res['embed_url'] == 'https://drive.google.com/file/d/1I1tBh-qRv80lNPIU6isZvzL_Uv8O8JHm/preview'


def test_google_drive_folder_is_not_a_highlight():
    assert not validate_highlight_url('https://drive.google.com/drive/folders/abc123')['valid']


def test_football_rows_follow_the_in_game_screen_and_fewer_fouls_lead():
    t1 = {'possession_pct': 55, 'shots': 11, 'fouls': 1, 'tackles': 12, 'saves': 0}
    t2 = {'possession_pct': 45, 'shots': 5, 'fouls': 2, 'tackles': 10, 'saves': 5}
    out = live._football_compare_rows([t1], [t2])
    labels = [r['label'] for r in out['rows']]
    assert labels == ['Shots', 'Fouls', 'Tackles', 'Saves']
    by = {r['label']: r for r in out['rows']}
    assert by['Fouls']['lead'] == 'a' and by['Shots']['lead'] == 'a' and by['Saves']['lead'] == 'b'


def test_third_place_falls_back_to_the_semi_finalists_who_lost():
    ctx = {'bracket_rounds': [
        {'round_label': 'Semi Finals', 'matches': [
            {'team1_name': 'A', 'team2_name': 'B', 'team1_is_winner': True, 'team2_logo_url': 'b.png'},
            {'team1_name': 'C', 'team2_name': 'D', 'team2_is_winner': True},
            {'team1_name': 'E', 'team2_name': 'F'}]},
        {'round_label': 'Final', 'matches': [{'team1_name': 'A', 'team2_name': 'D', 'team1_is_winner': True}]}]}
    assert detail_page._semifinal_losers(ctx) == [{'name': 'B', 'image': 'b.png'}, {'name': 'C', 'image': ''}]


def test_rule_steps_run_in_time_order_and_checkin_is_optional():
    class T:
        enable_check_in = True
        check_in_minutes_before = 15

    keys, steps = detail_page._rule_keys(T(), [{'best_of': 1}], 'vs')
    assert [s['title'] for s in steps] == ['Room opens', 'Check in', 'Kick-off', 'Late limit']
    assert [k['value'] for k in keys if not k['when']] == ['Best of 1']

    class N:
        enable_check_in = False

    _, steps = detail_page._rule_keys(N(), [{'best_of': 3}], 'vs')
    assert [s['title'] for s in steps] == ['Room opens', 'Kick-off', 'Late limit']
