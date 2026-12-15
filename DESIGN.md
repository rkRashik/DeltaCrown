# OwnLobby competition design

Competitive Editorial × Premium Sports Application. Start with the event, the player's immediate decision, and the next known time. Use game or tournament artwork to establish identity and use layout and typography to express the competition state. The first rollout covers the participant Hub, its match room, and rewards on Tournament Detail and Hub.

## Layout

- Registration and draw use a wide event image and a short entry panel. Match states move the decision and countdown to the foreground. A compact schedule and matches carry the rest of the journey.
- Rewards pair a large, type-led published pool with a featured champion and descending results rows. On a phone, the featured placement spans the width and the secondary placements read as rows. Use the existing OwnLobby coin label in the pool and accessible coin amounts in rows. Special-award marks identify the configured award and never imply a recipient.
- Match Lobby uses a field diagram and useful links while waiting. Once assigned, the participants become the main visual, with status, timing and actions alongside.
- Assigned lobbies and the Match Room share a fixture composition centered on the two participants. The Match Room puts the current phase and its progress directly below them. Credentials read as a short list beside the action for the current stage. Live alerts leave players on their chosen Hub section.
- Scope section styles to competition roots. Keep the app shell and the bottom dock in layout flow. Group with whitespace, tonal changes, and dividers where rows need separation.

## Foundations

The shared tokens are in `static/tournaments/css/competition-tokens.css`. Canvas `#0C0D0F`, raised graphite `#17191D`, ivory `#F2F1ED`, selection and prize gold `#CFA75A`. Semantic tints use green for confirmed/success, amber for waiting, red for error or live competition, and cool gray for neutral context. Gold marks the primary decision or a competitive achievement.

Use 12, 14, 16, 20, 25, 31 and 39px as a practical scale. DM Sans for UI and Barlow Semi Condensed for event and score display, with Noto Sans Bengali and platform fallbacks. Use regular and semibold in everyday controls, 1.5 body leading, and tabular numerals for amounts and times. Space in 4, 8, 16, 24, 32, 48 and 64px increments. Keep focus outlines visible, use 44px minimum touch areas, and honor reduced motion. Transitions support taps and disclosure, never requiring animation to understand a change.

Keep the established functional icon runtime for existing controls. Simplify its usage by removing decorative section icons. Original local vector art is reserved for the prize marks and the waiting field. Consider a single small icon set for a future app-wide rollout after compatibility review.

## Product references

[FACEIT](https://support.faceit.com/hc/en-us/articles/12348725948572-How-to-join-an-Overwatch-match) informed the staged match-room actions. [Apple Sports](https://apps.apple.com/us/app/apple-sports/id6446788829) and [FotMob](https://www.fotmob.com/) informed the short status, time and opponent hierarchy. [OneFootball](https://assets.ctfassets.net/furi30ndpl6w/3XfFMYeGBor5093JOuVJ8J/eac8b31a9e1ffd2da9a7c40222e3a403/20200629_OneFootball_Media_Release_Brand_Launch.pdf#page=2) informed the separation between the event and its coverage. [Linear](https://linear.app/now/behind-the-latest-design-refresh) informed quieter navigation and secondary surfaces.


### Competition records

Lead authenticated standings with the player's group. Keep the competition order consistent with the public table. Use tabular points, matches played and the applicable scoring difference. Show placeholders before the group has played. Mark qualification after the server settles the result. Give player names most of the mobile table width.

Keep the broadcast output separate from the director's controls. Draw names and avatars follow the published roster. Browser recording uses explicit capture permission. The clean feed supports OBS, and the browser download stays on the device. [Screen Capture API](https://developer.mozilla.org/en-US/docs/Web/API/Screen_Capture_API)

### Owner visual follow-up (2026-12-15)
Separate public coverage from the operator workspace. The draw's normal spectator page scrolls at a readable size; only explicit clean/chroma feeds retain broadcast scaling. Final groups use a full-width roster with an editorial result header. A phone match result uses a two-sided scoreline; active Hub timing leads the primary action. The TOC scheduling dialog separates rules from the authoritative preview, while retaining all existing controls. Public mobile detail separates artwork and the event title rather than layering text over a dark hero. These are visual changes, not owner acceptance; all states, physical devices and capture modes still need review.
