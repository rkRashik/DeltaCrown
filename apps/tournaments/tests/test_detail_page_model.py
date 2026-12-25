"""Public tournament page presentation model: bento layout, bracket slots and organizer widgets."""
from apps.tournaments.views import detail_page as dp

BASE = dict(step=False, feature=False, feed=False, snap=False, champ=False, media=False,
            stream=False, prizes=False, widgets=[], venue=False, about=False)


def spans(rows):
    """Every bento row adds up to the full 12-column grid."""
    total = 0
    for _, span in rows:
        total += span
        assert total <= 12
        total %= 12
    return total == 0


def test_pair_puts_wide_beside_narrow_and_lets_leftovers_span_the_row():
    assert dp._pair([('a', 'w'), ('b', 'n'), ('c', 'w')]) == [('a', 7), ('b', 5), ('c', 12)]
    assert dp._pair([('reg', 'n'), ('how', 'w')], narrow_first=True) == [('reg', 5), ('how', 7)]


def test_live_visitor_gets_prizes_beside_the_feed_and_no_duplicate_prize_card():
    rows = dp._layout('live', **{**BASE, 'feature': True, 'feed': True, 'prizes': True})
    keys = [k for k, _ in rows]
    assert rows[:4] == [('feature', 7), ('prize', 5), ('feed', 12), ('rules', 12)]
    assert keys.count('prize') == 1 and spans(rows)


def test_cancelled_and_registration_layouts_lead_with_their_state():
    assert dp._layout('cancelled', **BASE)[0] == ('cancel', 12)
    rows = dp._layout('registration', **BASE)
    assert rows[:2] == [('reg', 5), ('how', 7)] and spans(rows)
    assert dp._layout('upcoming', **{**BASE, 'step': True})[:2] == [('start', 5), ('step', 7)]


def test_seed_slots_read_as_people_not_codes():
    assert dp._seed_slot('A1 · Rafi') == {'seed': 'A1', 'name': 'Rafi', 'ghost': False}
    assert dp._seed_slot('Seed #3') == {'seed': '#3', 'name': 'Qualifier', 'ghost': True}
    assert dp._seed_slot('B2')['name'] == 'Group B #2'
    assert dp._seed_slot(None)['ghost'] is True


def test_widgets_render_only_with_content_and_never_the_placeholder_poll():
    placeholder = {'enabled': True, 'questions': [{'options': [{'name': 'Option A'}, {'name': 'Option B'}]}]}
    real = {'enabled': True, 'questions': [{'options': [{'name': 'Rafi'}, {'name': 'Nabila'}]}]}
    assert dp._widgets({'poll': placeholder}) == []
    assert dp._widgets({'poll': real}) == [('poll', 'w')]
    assert dp._widgets({'sponsor': {'enabled': True}}) == []
    assert dp._widgets({'sponsor': {'enabled': True, 'title': 'Nitro'}}) == [('sponsor', 'n')]
    assert dp._widgets({'sponsor': {'enabled': False, 'title': 'Nitro'}}) == []


def test_planned_knockout_slot_becomes_a_fixture_with_a_placeholder_side():
    it = {'kind': 'match', 'code': 'QF2', 'bo': 'BO3', 'at': '2026-12-25T15:30:00+00:00', 'mid': None,
          'a': {'id': 7, 'name': 'Tayeb Islam', 'img': ''}, 'b': {'tbd': 'Winner of P4'}}
    m = dp._planned_match(it)
    assert m['planned'] and m['id'] is None and m['best_of'] == 3 and m['round_label'] == 'QF2'
    assert (m['team1_id'], m['team1_name']) == (7, 'Tayeb Islam')
    assert (m['team2_id'], m['team2_name']) == (None, 'Winner of P4')
    assert m['schedule_day_key'] != 'tba'
    view = dp._match_view(m, slug='cup', fmt='group_playoff', kind='sport', terms=dict(dp.KIND_TERMS['sport']),
                          viewer_ids=set(), now=None, today=None, time_fmt='12h')
    assert view['tbd2'] and not view['tbd1'] and view['href'] == '' and view['section'] == 'next'
    assert view['stage'] == 'QF2' and view['bo'] == 'BO3'
    assert dp._match_view({**m, 'best_of': 1}, slug='cup', fmt='group_playoff', kind='sport',
                          terms=dict(dp.KIND_TERMS['sport']), viewer_ids=set(), now=None, today=None,
                          time_fmt='12h')['bo'] == ''  # BO1 says nothing, so it is not shown
