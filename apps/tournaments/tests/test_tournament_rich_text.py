import pytest

from apps.tournaments.services.public_presentation import public_description
from apps.tournaments.templatetags.tournament_filters import render_rulebook


def test_editor_html_keeps_literal_markup_and_supported_formatting():
    source = (
        '<h4>নিয়ম 🎮</h4><p><b>Bold</b> <i>italic</i><br>'
        'Type &lt;example&gt; literally. <u>Underlined</u></p>'
        '<blockquote>Play fair.</blockquote><hr><ul><li>One</li></ul>'
        '<ol><li>Two</li></ol><p><a href="https://example.com/rules">Rules</a></p>'
    )

    rendered = render_rulebook(source)

    assert rendered == source
    assert render_rulebook(rendered) == rendered


def test_legacy_markdown_renders_semantic_blocks_and_links():
    rendered = render_rulebook('# Match rules\n\n1. Join\n2. Play\n\n'
                               '> Play fair\n\n[Schedule](https://example.com)')

    assert '<h1>Match rules</h1>' in rendered
    assert '<ol>\n<li>Join</li>\n<li>Play</li>\n</ol>' in rendered
    assert '<blockquote>' in rendered
    assert '<a href="https://example.com">Schedule</a>' in rendered


@pytest.mark.parametrize('source', [
    'Welcome\n\n[Organizer Metadata]\nInternal notes',
    '<p>Welcome</p><div>[Organizer Metadata]</div><div>Internal notes</div>',
])
def test_public_description_excludes_legacy_metadata(source):
    assert 'Welcome' in public_description(source)
    assert 'Metadata' not in public_description(source)
    assert 'Internal notes' not in public_description(source)


def test_rich_text_removes_untrusted_presentation_attributes():
    assert render_rulebook('<p class="internal-layout" style="color:red">Rules</p>') == '<p>Rules</p>'
