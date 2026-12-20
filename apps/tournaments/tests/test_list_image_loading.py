"""OL-05: public tournament list images must not all load eagerly (template-source check, no database)."""
import re
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "tournaments" / "list.html"
IMG_TAG = re.compile(r"<img\b[^>]*>", re.S)


def _tags():
    return IMG_TAG.findall(TEMPLATE.read_text(encoding="utf-8"))


def test_card_posters_are_lazy_after_the_first_row_and_other_images_are_lazy_unless_above_the_fold():
    tags = _tags()
    assert len(tags) >= 4
    card_banners = [tag for tag in tags if '"thumb,card,large,hero"' in tag]
    assert len(card_banners) == 1
    # the first row of cards loads immediately (likely LCP imagery); the rest wait until scrolled near
    assert "{% if forloop.counter <= 4 %}eager{% else %}lazy{% endif %}" in card_banners[0]
    for tag in tags:
        assert 'decoding="async"' in tag, tag[:120]
    # only the hero poster and the hero/selected-game marks (all above the fold) may skip loading="lazy"
    eager = [tag for tag in tags if 'loading="lazy"' not in tag and tag is not card_banners[0]]
    assert len(eager) <= 3, [tag[:80] for tag in eager]


def test_fixed_size_icons_reserve_their_space():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'alt="" width="28" height="28"' in html
    assert 'alt="" width="36" height="36"' in html
