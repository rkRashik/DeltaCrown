# OwnLobby competition design

Calm, flat and sport-app clear. Start with the player's next decision and the next known time. Colour carries meaning only; everything else is graphite or ivory. The Hub, Tournament Detail, Match Center, Match Room, rewards and Arena share one token set and one set of components.

## Foundations

- Tokens: `static/tournaments/css/competition-tokens.css` (`--olc-*`). It covers the Hub, rewards, Match Room, Match Center and Arena. Dark is the platform default. The Hub alone has a light theme (`data-theme="light"` on its shell, saved in `localStorage['ol-hub-theme']`). The light accent text is `#7d5518` because the dark accent fails contrast on white. Detail, Match Room and Arena are dark only, like the rest of the platform.
- Type: Inter with Noto Sans Bengali, tabular figures for every score, time and count. No display or poster fonts. No Bangla text is written into the interface (English, visual first); Bangla names from data render normally.
- Shape: 16px radius for controls, 22 to 28px for cards and sheets, 44px minimum touch targets, one accent (gold).
- State colour: gold = your move, green = open or good, red = live, amber = waiting on someone, grey = finished. Say it with a dot, icon or colour first; add words only where the state would otherwise be unclear.
- Motion: spring easing on thumbs, sheets and taps. Everything respects `prefers-reduced-motion`. No blur on scrolling surfaces.

## Components

- Hub shell (`hx-*` in `hub.css`): top bar, bottom dock with a More sheet, sidebar on desktop. Segmented control (`hx-seg`) with a sliding thumb for every in-page switch; day strip (`hx-days`); filter and sort bottom sheet; shared empty state and skeleton; dialogs (`hx-dlg`) that are centred cards on desktop and bottom sheets on phones.
- Hub home: one match pass that changes with the player's situation (check-in, room open, in play, report, waiting, done), a short step track, and a flat updates feed. Standby and final-result cards replace the pass when there is nothing to do.
- Competition tables (`competition-tables.css`): the one group table used by the Hub and Tournament Detail. Qualification zones are a coloured edge plus a legend, "you" is a pill, the full table scrolls inside its card.
- Match Center (`match-center.css`, `_match_center_card.html`): the single match component. The scoreboard, per-game stats and watch or highlight links live here and nowhere else. Football shows possession, shots and cards; tactical shooters show maps and rounds; battle royale shows lobby placement and kills. The Hub match sheet and the Match Center page render the same card, and Arena rows open it.
- Tournament Detail: a wide poster beside a short fact list, flat `dx-panel` surfaces, one action card whose tone follows the registration state. On phones the header and bottom bar hide while scrolling down (`chrome-autohide.js`) and return on scroll up.
- Arena (`siteui/css/arena.css`, `siteui/js/arena.js`): game rail, Live / Fixtures / Results, a day strip, and one match row for every screen. Rows read left to right as status, two teams with scores, and a watch or open control. Battle royale rows show the lobby instead of two teams. Streams open in an in-page player.
- Toasts: one `DCToast` for the whole platform. It can carry an action (Join, Undo), swipes away and stacks under the header on phones.

## Per-game wording

The Hub reads its words from `hub_terms` in `views/hub.py`: football says Fixtures and Table, battle royale says Lobbies and Standings, everything else says Matches and Standings.

## Product references

[FACEIT](https://support.faceit.com/hc/en-us/articles/12348725948572-How-to-join-an-Overwatch-match) informed the staged match-room actions. [Apple Sports](https://apps.apple.com/us/app/apple-sports/id6446788829) and [FotMob](https://www.fotmob.com/) informed the short status, time and opponent hierarchy and the stacked-team match row. [OneFootball](https://assets.ctfassets.net/furi30ndpl6w/3XfFMYeGBor5093JOuVJ8J/eac8b31a9e1ffd2da9a7c40222e3a403/20200629_OneFootball_Media_Release_Brand_Launch.pdf#page=2) informed the separation between the event and its coverage. [Linear](https://linear.app/now/behind-the-latest-design-refresh) informed quieter navigation and secondary surfaces.

## Competition records

Lead authenticated standings with the player's group. Keep the competition order consistent with the public table. Use tabular points, matches played and the applicable scoring difference. Show placeholders before the group has played. Mark qualification after the server settles the result. Give player names most of the mobile table width.

Keep the broadcast output separate from the director's controls. Draw names and avatars follow the published roster. Browser recording uses explicit capture permission. The clean feed supports OBS, and the browser download stays on the device. [Screen Capture API](https://developer.mozilla.org/en-US/docs/Web/API/Screen_Capture_API)

Separate public coverage from the operator workspace. The draw's normal spectator page scrolls at a readable size; only explicit clean/chroma feeds retain broadcast scaling. Final groups use a full-width roster with an editorial result header. The TOC scheduling dialog separates rules from the authoritative preview, while retaining all existing controls.

## Open for owner review

These are visual changes, not owner acceptance. Physical phones, Safari and Firefox, a 360px Android width and every game state still need a human pass.
