"""Drive the real Quick Join page for the synthetic rehearsal players (Playwright, no database access).

Everything goes through the website: the player asks for a sign-in code, the code is read from
codes/<player>.txt (you or the Gmail connector drops it there), and the
join form is submitted like a person would. Nothing here writes results or bypasses a check.

  python ops/rehearsal/live_rehearsal.py join player2 [--headed]
  python ops/rehearsal/live_rehearsal.py all  [--delay 110]     # one at a time: the site allows 6 code requests per IP per 10 min

Config (private, gitignored): Documents/CommunityLaunch/rehearsal/config.json, see rehearsal.example.json.
"""
import argparse, json, re, sys, time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / 'Documents' / 'CommunityLaunch' / 'rehearsal'
CONFIG = HOME / 'config.json'
CODE_WAIT = 600  # seconds to wait for a code file


def load():
    cfg = json.loads(CONFIG.read_text(encoding='utf-8'))
    host = urlparse(cfg['join_url']).hostname or ''
    if host not in cfg.get('allowed_hosts', ['ownlobby.com', 'www.ownlobby.com']):
        sys.exit(f'Refusing {host}: not in allowed_hosts.')
    players = cfg['players']
    if len(players) > 8:
        sys.exit('At most 8 rehearsal players.')
    for p in players:  # only addresses the owner listed may ever be used
        if not re.fullmatch(cfg['email_pattern'], p['email']):
            sys.exit(f"{p['email']} does not match email_pattern.")
    return cfg, {p['name']: p for p in players}


def get_code(name):
    f = HOME / 'codes' / f'{name}.txt'
    f.parent.mkdir(parents=True, exist_ok=True)
    f.unlink(missing_ok=True)
    print(f'[{name}] waiting for the sign-in code: put it in {f}', flush=True)
    end = time.time() + CODE_WAIT
    while time.time() < end:
        if f.exists() and f.read_text().strip():
            return re.sub(r'\D', '', f.read_text())
        time.sleep(2)
    sys.exit(f'[{name}] no code received.')


def join(cfg, p, headed):
    from playwright.sync_api import sync_playwright
    prof = HOME / 'profiles' / p['name']
    shots = HOME / 'shots'
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(prof), headless=not headed, viewport={'width': 390, 'height': 800},
                                              http_credentials=cfg.get('basic_auth'))  # basic_auth is for the local UAT dry run only
        page = ctx.new_page()
        page.goto(cfg['join_url'], wait_until='domcontentloaded')
        if page.locator('#qj-email').count():
            page.fill('#qj-email', p['email'])
            page.locator('form:has(#qj-email) button[type=submit]').first.click()
            page.wait_for_selector('#qj-code', timeout=30000)
            page.fill('#qj-code', get_code(p['name']))
            page.locator('form:has(#qj-code) button[type=submit]').click()
            page.wait_for_load_state('domcontentloaded')
        join_form = page.locator('form:has(input[name=action][value=join])')
        if join_form.count() and not page.locator('.qj-done').count():
            for name, value in p['fields'].items():  # field names as on the page: user_id, username (in-game name)
                el = join_form.locator(f'[name="{name}"]')
                if el.count() and el.first.is_editable():
                    el.first.fill(value)
            if join_form.locator('[name=consent]').count():
                join_form.locator('[name=consent]').check()
            join_form.locator('button[type=submit]').last.click()
            try:
                page.wait_for_selector('.qj-done', timeout=30000)
            except Exception:  # keep evidence of what the page said instead of a bare timeout
                page.screenshot(path=str(shots / f"{p['name']}-FAILED-{int(time.time())}.png"), full_page=True)
                sys.exit(f"[{p['name']}] no result: {page.locator('.qj-alert').all_inner_texts() or page.url}")
        tone = page.locator('.qj-done').first.get_attribute('class') if page.locator('.qj-done').count() else 'NO-RESULT'
        page.screenshot(path=str(shots / f"{p['name']}-{int(time.time())}.png"), full_page=True)
        print(f"[{p['name']}] {tone}: {page.locator('.qj-done').first.inner_text()[:120] if 'qj-done' in tone else page.url}")
        ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['join', 'all'])
    ap.add_argument('player', nargs='?')
    ap.add_argument('--headed', action='store_true')
    ap.add_argument('--delay', type=int, default=110)
    a = ap.parse_args()
    cfg, players = load()
    names = [a.player] if a.cmd == 'join' else list(players)
    for i, n in enumerate(names):
        if i:
            time.sleep(a.delay)  # no bulk traffic: one player at a time
        join(cfg, players[n], a.headed)


if __name__ == '__main__':
    main()
