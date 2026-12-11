# OwnLobby UI and UX standards

Owner direction updated December 11, 2026. The organizer workspace uses a light-first, warm-neutral palette with restrained OwnLobby gold. Historical neon and glass treatments are superseded for organizer tools. Existing public esports artwork remains part of the brand.

## Foundations

- Use the shared OwnLobby font system. Set a readable body size and line height, with a modular scale near 1.25 where the content calls for it. Keep long-form content near 65 characters per line.
- Use an 8px spacing rhythm with 4px subdivisions. Establish hierarchy through spacing, typography and surface contrast before adding borders.
- Use one icon family with consistent stroke weight. Icons should clarify actions and states. Icon-only controls require accessible names and tooltips.
- Use semantic surface, text, border, action, focus, success, warning, information and danger tokens in both supported themes. Gold is an accent. Status always includes a readable label.
- Apply a restrained 60–30–10 color balance when appropriate. Avoid nested cards, decorative glass, neon, excessive gradients and repetitive pills.

## Interaction and accessibility

- Meet WCAG 2.2 AA. Verify contrast in rendered states, keyboard navigation, visible focus, target sizes, labels and reading order.
- Dialogs and drawers require focus management, Escape dismissal and focus return. Destructive actions require explicit confirmation and server authorization.
- Provide meaningful loading, empty, error, success, disabled and offline states. Explain blocked actions and recovery steps.
- Use optimistic updates only for reversible actions with rollback. Keep unsaved edits visible and protect them during navigation.
- Respect reduced motion. Transitions should communicate a state change and avoid layout shift.

## Tournament workspace

- Navigation follows organizer tasks and preserves deep links, browser history and refresh behavior. Guided recommendations complement unrestricted authorized navigation.
- Identity uses tournament artwork first, then game artwork or a clean fallback. Names remain discoverable in full.
- Switching and all direct routes and APIs enforce tournament ownership or an active scoped assignment. Cross-tournament administration requires an authorized superadministrator.
- Settings use dedicated categories, independently scoped saves and validation. Partial saves must preserve unrelated fields. Avoid raw JSON where structured controls can preserve the supported contract.
- Dates persist as timezone-aware instants. Editors explicitly identify the timezone used for displayed values and convert consistently through save and reload.
- Game metadata and supported capabilities determine rosters, scoring, maps, veto, placements and series controls.
- Rich text shares safe server rendering and sanitization. Supported formatting must survive edit, save, reload and public rendering, including Bangla and English.
- Invitations and membership interfaces identify roles, ownership, expiration and resend states where supported. Secrets and private payment details stay behind the appropriate permissions.

## Verification

Inspect populated and empty states in Chrome and Edge at 1280×720, 1366×768, 1440×900 and 1920×1080, including 125% scaling. Maintain 768px and 390px compatibility. Record observed defects separately from hypotheses and baseline failures. Passing scanners and rendered pages are evidence for specific checks, never proof of a completed workflow or owner acceptance.
