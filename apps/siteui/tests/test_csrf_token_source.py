"""Production marks the CSRF cookie HttpOnly, so a script that only reads the cookie sends an empty token and gets 403."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# No template loads these old scripts.
UNUSED = {'game-id-prompt.js', 'sponsorship.js', 'team_create.js', 'admin_ranking.js', 'team-join-modern.js',
          'team-list-premium.js', 'tournament-detail.js', 'profile_v3.js'}


def test_no_script_depends_on_reading_the_csrf_cookie():
    broken = []
    for path in [*(ROOT / 'static').rglob('*.js'), *(ROOT / 'templates').rglob('*.html')]:
        source = path.read_text(encoding='utf-8', errors='replace')
        if ('csrftoken=' in source or "'csrftoken'" in source) and path.name not in UNUSED and not any(
                token in source for token in ('csrf-token', 'csrfmiddlewaretoken', '{{ csrf_token }}', 'csrfToken')):
            broken.append(path.relative_to(ROOT).as_posix())
    assert broken == []
