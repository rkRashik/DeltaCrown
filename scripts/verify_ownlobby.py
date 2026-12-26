"""Local rebrand verification; requires the strictly isolated brand QA settings.

Example: python scripts/verify_ownlobby.py
Set DATABASE_URL_TEST to a local disposable database named ownlobby_test first.
Reports are written only under ignored Artifacts/ownlobby/.
"""
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import hashlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "deltacrown.settings_brand_qa")
if os.environ["DJANGO_SETTINGS_MODULE"] != "deltacrown.settings_brand_qa":
    raise SystemExit("Use deltacrown.settings_brand_qa; production settings are forbidden for this check.")

BASELINE = "8270018c536df41dcd869c3f4412c3c62a1d685b"
# Reviewed template URL-tag changes (Batch E). Unlike a blanket exemption, each file must still contain EXACTLY
# these tags (normalised, "as name" removed): any other added, removed or edited {% url %} tag is reported.
# Reason: the password-change pages linked to the non-existent user_profile:settings_v3 (HTTP 500 for every
# signed-in user); the reset pages now use named routes instead of a hard-coded path.
URL_TAG_PATTERN = r"{%\s*url\b.*?%}"
REVIEWED_URL_TAGS = {
    # Account menu and drawer rebuilt: wallet link added, items regrouped.
    "templates/partials/primary_navigation.html": [
        "{% url 'user_profile:public_profile' request.user.username %}",
        "{% url 'economy:wallet_hub' %}",
        "{% url 'user_profile:settings' %}",
        "{% url 'siteui:community' %}",
        "{% url 'user_profile:public_profile' request.user.username %}",
        "{% url 'economy:wallet_hub' %}",
        "{% url 'organizations:team_invites' %}",
        "{% url 'user_profile:settings' %}",
    ],
    # Organization page rebuilt: manage link (header and Leadership) and new-team links (header and empty state).
    "templates/organizations/org/org_detail.html": [
        "{% url 'organizations:org_control_plane' org_slug=organization.slug %}",
        "{% url 'organizations:team_create' %}",
        "{% url 'organizations:team_create' %}",
        "{% url 'organizations:org_control_plane' org_slug=organization.slug %}",
    ],
    # Organization create rebuilt: someone who already owns one gets links to it instead of the form.
    "templates/organizations/org/org_create.html": [
        "{% url 'organizations:org_directory' %}",
        "{% url 'organizations:organization_detail' org_slug=owned_org.slug %}",
        "{% url 'organizations:org_control_plane' org_slug=owned_org.slug %}",
    ],
    # Invitations page rebuilt: links to find a team and to withdraw a join request.
    "templates/organizations/team/team_invites.html": [
        "{% url 'organizations:team_find' %}",
        "{% url 'organizations_api:team_withdraw_application' r.team.slug %}",
    ],
    # Organization settings rebuilt: public page link and new-team link; everything else posts to /api/vnext/orgs/.
    "templates/organizations/org/org_control_plane.html": [
        "{% url 'organizations:organization_detail' org_slug=organization.slug %}",
        "{% url 'organizations:team_create' %}",
    ],
    # Organization directory rebuilt as a league table: create link, one link per leader card and one per standings row.
    "templates/organizations/org/org_directory.html": [
        "{% url 'organizations:org_create' %}",
        "{% url 'organizations:organization_detail' org_slug=org.slug %}",
        "{% url 'organizations:organization_detail' org_slug=org.slug %}",
    ],
    # Team page rebuilt: back link to the team list, one manage link and one sign-in link.
    "templates/organizations/team/partials/_body.html": [
        "{% url 'organizations:vnext_hub' %}",
        "{% url 'organizations:team_manage' team.slug %}",
        "{% url 'account:login' %}",
    ],
    # Team discovery and the rankings page rebuilt on the shared tokens; the rankings page filters by game with real links.
    "templates/competition/leaderboards/leaderboard_global.html": [
        "{% url 'competition:leaderboard_global' %}",
        "{% url 'competition:leaderboard_game' cfg.game_id %}",
    ],
    "templates/organizations/hub/team_hub.html": [
        "{% url 'competition:leaderboard_global' %}",
        "{% url 'organizations:team_create' %}",
        "{% url 'organizations:team_find' %}",
        "{% url 'competition:leaderboard_global' %}",
        "{% url 'organizations:team_find' %}",
        "{% url 'organizations:team_create' %}",
        "{% url 'organizations:organization_detail' org.slug %}",
    ],
    # Profile owners change their photo and cover in place; the buttons post to the existing settings upload endpoint.
    "templates/user_profile/profile/public_profile.html": [
        "{% url 'user_profile:upload_media' %}",
        "{% url 'user_profile:upload_media' %}",
        "{% url 'user_profile:upload_media' %}",
        "{% url 'account:login' %}",
    ],
    "templates/account/password_change_done.html": [
        "{% url 'user_profile:profile_settings' %}",
        "{% url 'user_profile:profile_public' username=request.user.username %}",
    ],
    "templates/account/password_change_form.html": [
        "{% url 'account:password_change' %}",
        "{% url 'user_profile:profile_settings' %}",
    ],
    "templates/account/password_reset_confirm.html": [
        "{% url 'account:password_reset' %}",
        "{% url 'account:login' %}",
    ],
    "templates/account/password_reset_done.html": [
        "{% url 'account:login' %}",
        "{% url 'account:password_reset' %}",
    ],
    # Discovery redesign: cards and the spotlight open the tournament page (it carries the manage and hub actions);
    # the rail links your events to their hub or page, and hosting goes to the creation wizard.
    "templates/tournaments/list.html": [
        "{% url 'tournaments:detail' t.slug %}",
        "{% url 'tournaments:detail' t.slug %}",
        "{% url 'tournaments:tournament_hub' mt.slug %}",
        "{% url 'tournaments:detail' mt.slug %}",
        "{% url 'tournaments:detail' t.slug %}",
        "{% url 'tournaments:list' %}",
        "{% url 'tournaments:create' %}",
        "{% url 'tournaments:tournament_hub' mt.slug %}",
        "{% url 'tournaments:detail' mt.slug %}",
        "{% url 'tournaments:create' %}",
        "{% url 'tournaments:detail' w.tournament_slug %}",
    ],
    # Tournament UX refinement: battle royale hubs link the public leaderboard instead of a bracket.
    # Hub rebuild: the desktop sidebar's event card (poster + name) links back to the public tournament page.
    "templates/tournaments/hub/_sidebar.html": [
        "{% url 'tournaments:detail' slug=tournament.slug %}",
    ],
    # OL-16: the shared Hub rewards board only reads the authenticated endpoint.
    "templates/tournaments/hub/_tab_prizes.html": [
        "{% url 'tournaments:hub_prize_claim_api' slug=tournament.slug %}",
    ],
    # OL-16: Draw Director opens the same public draw in clean broadcast mode.
    "templates/tournaments/draw_director.html": [
        "{% url 'tournaments:detail' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'toc:hub' tournament.slug %}",
        "{% url 'toc:hub' tournament.slug %}",
        "{% url 'tournaments:detail' tournament.slug %}",
        "{% url 'toc:hub' tournament.slug %}",
        '{% url "tournaments:smart_group_presets" tournament.slug %}',
    ],
    # Live Draw Spectator: links back to tournament detail and to the participant's Tournament Hub.
    "templates/tournaments/draw_spectator.html": [
        "{% url 'tournaments:tournament_hub' tournament.slug %}",
        "{% url 'tournaments:detail' tournament.slug %}",
        "{% url 'tournaments:tournament_hub' tournament.slug %}",
    ],
    # OL-16: read-only same-origin public live draw embedded in the Hub.
    "templates/tournaments/hub/_tab_overview.html": [
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
        "{% url 'tournaments:group_draw_live' tournament.slug %}",
    ],
    # TOC rebuild: the menu and the tool pages get their addresses from apps/tournaments/views/toc.py.
    "templates/tournaments/toc/base.html": [],
    "templates/tournaments/toc/form_configuration.html": ["{% url 'toc:registration_method' tournament.slug %}"],
    # Public tournament page rebuild: detail.html is now a shell; its links (Match Center, withdraw, notify captain)
    # live in the detailPages partials, which are new files. The one-file mobile template was removed.
    "templates/tournaments/detailPages/detail.html": [],
    # Match Center rewrite (one responsive layout, shared card): the same four routes, without the duplicate links.
    "templates/tournaments/public/live/match_detail.html": [
        "{% url 'tournaments:detail' tournament.slug %}",
        "{% url 'tournaments:match_room' tournament.slug match.id %}",
        "{% url 'tournaments:tournament_hub' tournament.slug %}",
        "{% url 'tournaments:bracket' tournament.slug %}",
    ],
    # Arena rewrite: one responsive page; the data endpoint is reversed instead of hard-coded in the script.
    "templates/Arena.html": [
        "{% url 'siteui:arena_data' %}",
    ],
    # Dashboard rewrite: one responsive page; the phone and desktop copies and their hard-coded team links became one set.
    # Follow requests page redesign: a back link to the dashboard, where the requests are now announced.
    "templates/user_profile/follow_requests.html": [
        "{% url 'dashboard:index' %}",
    ],
    # Follow requests moved here from settings (owner request): one "Needs you" link to the existing requests page.
    "templates/dashboard/index.html": [
        "{% url 'user_profile:profile' username=request.user.username %}",
        "{% url 'tournaments:browse' %}",
        "{% url 'user_profile:follow_requests_page' request.user.username %}",
        "{% url 'tournaments:browse' %}",
        "{% url 'tournaments:browse' %}",
        "{% url 'organizations:team_find' %}",
        "{% url 'organizations:team_create' %}",
    ],
    # Hub rewrite: the bottom dock links to the leaderboard and the two support links became one header button.
    "templates/tournaments/hub/hub.html": [
        "{% url 'tournaments:detail' slug=tournament.slug %}",
        "{% url 'tournaments:tournament_hub' tournament.slug %}",
    ],
    # Match room waiting screen: added a way back to the Hub.
    "templates/tournaments/match_room/room.html": [
        "{% url 'tournaments:tournament_hub' slug=tournament.slug %}",
        "{% url 'tournaments:tournament_hub' slug=tournament.slug %}",
    ],
    # Results page rebuilt in the event page style.
    "templates/tournaments/public/live/results.html": [
        "{% url 'tournaments:detail' tournament.slug %}",
        "{% url 'tournaments:match_detail' tournament.slug m.id %}",
    ],
}


def url_routes(text):
    # Capturing a reversed URL with "as name" preserves its route and arguments.
    return [re.sub(r"\s+as\s+\w+\s*%}", " %}", tag) for tag in re.findall(URL_TAG_PATTERN, text, re.S)]


def url_contract_changed(name, before, source):
    """True when the template's {% url %} tags differ from the baseline and from the reviewed expectation."""
    if before is None:
        return False
    current = url_routes(source)
    if name in REVIEWED_URL_TAGS:
        return current != REVIEWED_URL_TAGS[name]
    expected = url_routes(before)
    return expected != current


def original(path):
    result = subprocess.run(["git", "show", f"{BASELINE}:{path}"], cwd=ROOT, capture_output=True)
    return result.stdout.decode("utf-8-sig") if result.returncode == 0 else None


def run(*, collect_static=False):
    import django
    django.setup()
    from django.conf import settings
    from django.contrib.staticfiles import finders
    from django.template import engines

    report = {"baseline": BASELINE, "new_failures": []}
    provenance = json.loads((ROOT / "branding/approved-assets.json").read_text(encoding="utf-8"))
    bad_assets = []
    for row in provenance["files"]:
        path = ROOT / row["path"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            bad_assets.append(row["path"])
    report["approved_asset_copies"] = {"checked": len(provenance["files"]), "mismatches": bad_assets}
    report["new_failures"] += [f"Approved asset changed: {name}" for name in bad_assets]
    paths = [value for value in settings.BRAND.values() if isinstance(value, str) and value.startswith("ownlobby/")]
    missing = [name for name in paths if not finders.find(name)]
    report["brand_paths"] = {"checked": len(paths), "missing": missing}
    report["new_failures"] += [f"Missing brand asset: {name}" for name in missing]

    engine = engines["django"].engine
    compiled, existing = 0, []
    for path in (ROOT / "templates").rglob("*.html"):
        if "My drafts" in path.parts:
            continue
        name = path.relative_to(ROOT).as_posix()
        try:
            engine.from_string(path.read_text(encoding="utf-8-sig"))
            compiled += 1
        except Exception as error:
            before = original(name)
            try:
                if before is None:
                    raise RuntimeError("No checkpoint version")
                engine.from_string(before)
            except Exception:
                existing.append({"path": name, "error": str(error)})
            else:
                report["new_failures"].append(f"Template regression: {name}: {error}")
    report["templates"] = {"compiled": compiled, "existing_failures": existing}

    changed = subprocess.check_output(["git", "diff", "--name-only", BASELINE], cwd=ROOT, text=True).splitlines()
    changed += subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT, text=True).splitlines()
    changed = sorted(set(changed))
    syntax_errors = []
    url_changes = []
    for name in changed:
        path = ROOT / name
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8-sig", errors="replace") if path.suffix in {".py", ".html"} else ""
        if path.suffix == ".py":
            try:
                ast.parse(source)
            except SyntaxError as error:
                syntax_errors.append({"path": name, "error": str(error)})
        if path.suffix == ".html":
            before = original(name)
            if url_contract_changed(name, before, source):
                url_changes.append(name)
    report["python_syntax_errors"] = syntax_errors
    report["template_url_tag_changes"] = url_changes
    report["new_failures"] += [f"Python syntax: {row['path']}" for row in syntax_errors]
    report["new_failures"] += [f"Template URL contract changed: {name}" for name in url_changes]

    name = "templates/user_profile/profile/settings_control_deck.html"
    before, after = original(name), (ROOT / name).read_text(encoding="utf-8")
    patterns = {
        "ids": r'\bid=["\']([^"\']+)["\']',
        "field_names": r'\bname=["\']([^"\']+)["\']',
        "tab_values": r'name=["\']settings_tab["\'][^>]*value=["\']([^"\']+)',
        "csrf_tags": r"{%\s*csrf_token\s*%}",
        "url_tags": URL_TAG_PATTERN,
    }
    contracts = {key: re.findall(pattern, before, re.S) == re.findall(pattern, after, re.S) for key, pattern in patterns.items()}
    # These are the only authorized changes inside existing settings scripts.
    for old, new in [
        ("new Notification('DeltaCrown - New Request'", "new Notification('OwnLobby - New Request'"),
        ("new Notification('DeltaCrown - Request Update'", "new Notification('OwnLobby - Request Update'"),
        ("role in the DeltaCrown server.", "role in the OwnLobby server."),
        ("icon: '/static/img/logo.png'", "icon: '{% static brand.apple_icon %}'"),
        # Phone photo controls: the avatar overlay is hidden on phones, so the tap binds to the avatar block.
        ("querySelector('.group\\\\/avatar .cursor-pointer');", "querySelector('.group\\\\/avatar');"),
        ("if (avatarTrigger) avatarTrigger.addEventListener('click', function() {", "if (avatarTrigger) avatarTrigger.addEventListener('click', function(e) {"),
        ("            document.getElementById('avatar-upload').click();", "            if (e.target.id !== 'avatar-upload') document.getElementById('avatar-upload').click();"),
        # Plain section names in the header and phone detail bar (labels only).
        ("            identity: 'Identity', about: 'About', connections: 'Connections',\n            security: 'Security', privacy: 'Privacy & Visibility', platform: 'Platform',\n            notifications: 'Notifications', recruitment: 'Career & LFT',\n            passports: 'Game Passports', matchmaking: 'Competitive Hub',\n            loadout: 'Pro Loadout', inventory: 'Inventory', stream: 'Live Feed',\n            community: 'Community', billing: 'Wallet', danger: 'Danger Zone'", "            identity: 'Profile', about: 'About you', connections: 'Contact and links',\n            security: 'Security', privacy: 'Privacy', platform: 'Language and region',\n            notifications: 'Notifications', recruitment: 'Career',\n            passports: 'Game passports', matchmaking: 'Competitive Hub',\n            loadout: 'Gear', inventory: 'Inventory', stream: 'Streaming',\n            community: 'Community', billing: 'Wallet', danger: 'Danger zone'"),
        ("            identity: 'Identity',\n            connections: 'Connections',\n            about: 'About',\n            recruitment: 'Career & LFT',\n            passports: 'Game Passports',\n            loadout: 'Pro Loadout',\n            stream: 'Live Feed',\n            privacy: 'Privacy & Visibility',\n            security: 'Security',\n            notifications: 'Notifications',\n            platform: 'Platform',\n            community: 'Community',\n            billing: 'Wallet',\n            inventory: 'Inventory',\n            danger: 'Danger Zone'", "            identity: 'Profile',\n            connections: 'Contact and links',\n            about: 'About you',\n            recruitment: 'Career',\n            passports: 'Game passports',\n            loadout: 'Gear',\n            stream: 'Streaming',\n            privacy: 'Privacy',\n            security: 'Security',\n            notifications: 'Notifications',\n            platform: 'Language and region',\n            community: 'Community',\n            billing: 'Wallet',\n            inventory: 'Inventory',\n            danger: 'Danger zone'"),
        # Live Feed save kept only non-stream links, so saving Twitch deleted YouTube (and back).
        ("            {% if link.platform != 'twitch' and link.platform != 'youtube' %}\n                existingLinks.push({", "            {% if link.platform %}\n                if ('{{ link.platform }}' !== platform) existingLinks.push({"),
        ("const bannerUpload = document.getElementById('banner-upload');\n", "const bannerUpload = document.getElementById('banner-upload'); document.querySelector('.dc-cover-change')?.addEventListener('click', () => bannerUpload?.click());\n"),
    ]:
        before = before.replace(old, new)
    scripts = r"<script\b[^>]*>.*?</script\s*>"
    contracts["inline_script_behavior"] = re.findall(scripts, before, re.S) == re.findall(scripts, after, re.S)
    for name in ["apps/user_profile/urls.py", "static/user_profile/js/oauth_linked_accounts.js", "templates/user_profile/profile/settings/partials/_game_passports.html"]:
        base, now = original(name), (ROOT / name).read_text(encoding="utf-8-sig")
        if name.endswith(".py"):
            contracts[name] = base == now
            continue
        # Owner asked for a new Game passports page (2026-12-26): the look may change; ids, actions and endpoints may not.
        hooks = r"""\bid="[\w-]+"|data-action="[\w-]+"|data-policy-[\w-]+|'/[\w/-]+/api/[^']+'|action === '[\w-]+'"""
        contracts[name] = set(re.findall(hooks, base)) <= set(re.findall(hooks, now))
    report["settings_contracts"] = contracts
    report["new_failures"] += [f"Settings contract changed: {key}" for key, ok in contracts.items() if not ok]
    migrations = [name for name in changed if "migrations" in Path(name).parts]
    report["modified_migrations"] = migrations
    approved = {
        "apps/common/migrations/0002_publishedmedia.py",  # OL-08: additive PublishedMedia table, reviewed
        "apps/accounts/migrations/0003_emailotp_login_purpose.py",  # CL-02: adds a choice value, no schema change
        "apps/tournaments/migrations/0066_tournament_join_link.py",  # CL-02: additive TournamentJoinLink table
        "apps/tournaments/migrations/0067_pool_draw_external_room.py",  # CL-03: additive PoolDraw/ExternalRoom tables
        "apps/tournaments/migrations/0068_registration_duo_partner.py",  # CL-04: nullable Registration.partner plus a partial unique constraint
        "apps/tournaments/migrations/0069_share_clips.py",  # Share Clips: additive GoogleDriveConnection, TournamentClipSettings, ClipSubmission tables
        "apps/tournaments/migrations/0070_clip_access_policy.py",  # Share Clips: additive access_policy column
        "apps/tournaments/migrations/0071_clip_kind.py",  # TOC media library: additive ClipSubmission.kind column with a default
        "apps/tournaments/migrations/0073_clip_review.py",  # nullable library metadata and explicit review audit
        "apps/tournaments/migrations/0074_clip_youtube_video_id.py",  # nullable public YouTube video ID
        "apps/tournaments/migrations/0075_clip_trim_window.py",  # nullable playback start/end seconds, file untouched
        "apps/tournaments/migrations/0076_media_editor_role.py",  # data only: adds the "Media editor" staff role if missing
        "apps/games/migrations/0016_real_mobile_id_lengths.py",  # data only: mobile game ID length rules
        "apps/user_profile/migrations/0050_efootball_public_name.py",  # TUI-59: data only, public name instead of the eFootball sign-in ID
        "apps/tournaments/migrations/0077_prize_money_and_awards.py",  # prize money and item columns; money-only prizes move out of the coins column
        "apps/tournaments/migrations/0072_clip_is_published.py",  # Public match clips: additive ClipSubmission.is_published flag, default False
        "apps/games/migrations/0015_efootball_casual_identity_defaults.py",  # OL-15: data only, eFootball identity field defaults
        "apps/user_profile/migrations/0049_userprofile_google_avatar_url.py",  # CL-08: optional Google avatar URL
        "apps/organizations/migrations/0050_org_settings_fields.py",  # Org settings: additive profile columns (tag, twitch, recruiting, verification request), all with defaults
        "apps/organizations/migrations/0051_org_activity_and_address.py",  # Org audit log table + previous_slug/slug_changed_at (nullable/blank), additive
        "apps/staffconsole/migrations/__init__.py",  # New staff console app package
        "apps/staffconsole/migrations/0001_daily_visit.py",  # New table for the real-visitor counter: day + hashed visitor, additive
        "apps/staffconsole/migrations/0002_staff_two_factor.py",  # New table for staff two-step sign-in secrets and hashed recovery codes, additive
        "apps/economy/migrations/0016_fortress_clawback_action.py",  # Adds the CLAWBACK choice to the Fortress audit log; choices only, no SQL change
    }
    report["new_failures"] += [f"Unexpected migration: {name}" for name in migrations if name not in approved]
    if collect_static:
        from django.core.management import call_command
        from django.test import override_settings
        output = ROOT / "Artifacts/readiness/collected-static"
        with override_settings(STATIC_ROOT=output, STORAGES={**settings.STORAGES, "staticfiles": {"BACKEND": "deltacrown.storage.RobustStaticFilesStorage"}}):
            call_command("collectstatic", interactive=False, verbosity=0)
            manifest = json.loads((output / "staticfiles.json").read_text(encoding="utf-8"))["paths"]
            critical = [settings.BRAND["logo_dark"], settings.BRAND["logo_light"], "ownlobby/brand.css", "ownlobby/manifest.webmanifest", "community/build/data.js", "community/build/cards.js", "community/build/rails.js", "community/build/composer.js", "community/build/tweaks-panel.js", "community/build/app.js", "dist/tailwind.css", "css/design-tokens.css"]
            unresolved = [name for name in critical if name not in manifest or not (output / manifest[name]).is_file()]
            report["production_static_collection"] = {"critical_checked": len(critical), "unresolved": unresolved}
            report["new_failures"] += [f"Unresolved hashed asset: {name}" for name in unresolved]
    target = ROOT / "Artifacts/ownlobby/final-verification.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"approved_assets": len(provenance["files"]), "templates_compiled": compiled,
                      "existing_template_failures": len(existing), "settings_contracts_preserved": all(contracts.values()),
                      "new_failures": report["new_failures"]}, indent=2))
    return bool(report["new_failures"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-static", action="store_true", help="Also run production static storage into ignored local QA output.")
    raise SystemExit(run(collect_static=parser.parse_args().collect_static))
