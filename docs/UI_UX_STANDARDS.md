# OwnLobby UI/UX Design & Engineering Standards

This document defines the canonical design language, layout tokens, responsive patterns, and interaction standards for OwnLobby's web and mobile-web interfaces. Every UI change and future coding agent MUST follow these principles to keep the product feeling intentional, native-app-grade, and cohesive.

---

## 1. Visual Identity & Color System (60–30–10 Principle)

OwnLobby is an esports competition platform built for daily mobile and desktop players. Chrome stays quiet so match data, standings, and event artwork carry the visual weight.

| Role | Token | Value | Usage |
| :--- | :--- | :--- | :--- |
| **60% Canvas** | `--ol-canvas` | `#0B0C0F` | Page background (warm deep charcoal, never pure `#000000`) |
| **30% Surface 1** | `--ol-surface-1` | `#13151A` | Primary flat content bands, standings tables, fixture lists |
| **30% Surface 2** | `--ol-surface-2` | `#1A1D24` | Elevated controls, active pills, modal shells |
| **30% Surface 3** | `--ol-surface-3` | `#232730` | Hover states, segmented active chips |
| **Hairline Divider** | `--ol-hairline` | `rgba(255, 255, 255, 0.06)` | Row dividers and subtle container edges |
| **10% Brand Accent** | `--ol-gold` | `#D8B36A` | Active navigation, primary CTA, personal highlight (`YOU`), active tab indicator |
| **Text Primary** | `--ol-ink` | `#F5F4F0` | Primary headings, player names, scores, key figures |
| **Text Secondary** | `--ol-ink-2` | `#A8ADB8` | Subtitles, metadata, secondary labels |
| **Text Muted** | `--ol-ink-3` | `#6E7482` | Timestamps, column headers, inactive icons |

### Semantic Status Colors (Restrained)
Use semantic colors strictly to carry state meaning, never for decoration:
- **Success / Direct Qualification / Verified:** `#34D399` (subtle 12% tinted background when pill-badged)
- **Warning / Second Chance / Pending:** `#F59E0B`
- **Live / Urgent / Closed:** `#F87171`

### Avoid
- Neon or multi-hue borders around every card.
- Pure `#000000` canvas paired with harsh glowing shadows.
- Decorative background blobs, glassmorphism without spatial purpose, or badges styled like clickable buttons.

---

## 2. Spacing System (8-Point Grid)

All layout spacing, margins, paddings, and gaps MUST adhere to the 8-point scale:

- `4px` — Micro-gaps (icon-to-label nudge, inline badge spacing)
- `8px` — Compact row gaps, grouped elements, tight chip spacing
- `16px` — Mobile page horizontal gutters, band padding, card internal padding
- `24px` — Section separation on mobile, desktop card padding
- `32px` — Major vertical rhythm between unrelated page sections
- `48px` — Desktop outer margins and generous hero separation

Eliminate arbitrary one-off pixel values (`11px`, `13px`, `18px`, `22px`) in layout containers.

---

## 3. Modular Typography (1.25 Scale)

- **Interface Font:** `-apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", system-ui, sans-serif`
- **Numeric Alignment:** Always apply `font-variant-numeric: tabular-nums` to scores, match times, countdowns, standings columns, and counters.
- **Scale:**
  - `12px` (`0.75rem`, 500) — Table column headers, timestamps, micro labels
  - `14px` (`0.875rem`, 400–600) — Body text, fixture names, list items
  - `16px` (`1rem`, 600) — Section titles, group names, modal headings
  - `20px` (`1.25rem`, 600–700) — Primary status titles, sub-headers
  - `25px–31px` (`1.56rem–1.95rem`, 650–700, `-0.02em`) — Page & hero titles
- **Readability:** Cap long-form prose (announcements, rulebooks, descriptions) at `65ch`.
- **Sentence case** for UI labels and section headings; reserve uppercase only for compact 1–2 word micro-tags (`LIVE`, `FT`, `YOU`).

---

## 4. Iconography

- Use **Lucide** as the single coherent icon library across all tournament, hub, detail, and navigation interfaces (`16px` or `18px`, `1.75` stroke weight).
- Icons inherit their text role color (`--ol-ink-2` or `--ol-ink-3`); only active navigation or semantic status indicators receive accent color.
- Do not mix emojis into navigation tabs, status labels, or section titles.

---

## 5. Native-First Surface & Layout Discipline

### No Nested Card Soup
- **Never nest bordered rounded cards inside another bordered rounded card.**
- Prefer **flat surface bands** (`--ol-surface-1`) separated by `16px–24px` of canvas whitespace and `1px` internal hairline row dividers (`--ol-hairline`), matching native iOS/Android sports apps (FotMob, Apple Sports).
- Section headers sit on a **single horizontal row** (`title` left, optional `See all` text link right) — never wrap action links onto a second line below the heading.
- List item trailing chevrons/arrows (`↗`, `›`) must always align cleanly to the far right (`margin-left: auto`).

### Mobile-First Sports Data Patterns (`320px–430px`)
1. **Match Fixtures (No `moha...` Truncation):**
   - On mobile (`< 640px`), render fixtures as a **2-row stacked matchup** on the left (22px avatar + full player/team name + inline score if live/final) with a vertical hairline divider and compact right-aligned time/status column (`Dec 17` / `7:00 PM`, `LIVE`, `FT`, or `TBD`).
   - Never display fake `0 VS 0` scores for unplayed scheduled matches.
   - On desktop (`>= 640px`), use the symmetrical centered horizontal scoreline layout (`Player A [AV]  7:00 PM  [AV] Player B`).
2. **Standings Tables (Zero Mid-Character Clipping):**
   - Always allocate compact fixed widths to numeric columns (`#`: `24px`, `P`: `28px`, `GD`: `32px`, `PTS`: `36px`) so the `Player` column receives maximum horizontal width.
   - Apply `min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap` directly to the name text node (never on a `display: flex` container, which causes mid-character clipping).
3. **Knockout Brackets on Mobile:**
   - Default mobile viewports (`< 768px`) to a focused single-round card view (`Round of 16`, `Quarter-finals`, `Semi-finals`, `Final`) with a horizontal round switcher plus `Full Tree` option. Never clip half of the next round off the screen by default.
4. **Navigation Tabs:**
   - Use a single-row horizontally scrollable underline tab bar (`44px` minimum tap height, `2px` gold active underline) rather than wrapped multi-row bordered button grids.

---

## 6. Motion & Micro-Interactions

- Follow purposeful easing curves: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`.
- Never use `transition: all`; transition explicit properties (`transform`, `opacity`, `background-color`, `color`).
- Provide crisp tactile feedback on buttons (`:active { transform: scale(0.98); }`).
- Minimum interactive touch target: `44×44px`.
- Respect `@media (prefers-reduced-motion: reduce)` globally.
- Notifications/toasts must anchor to safe areas (never overlapping top navbars or bottom docks), support direct click-to-dismiss `[×]`, `Escape`, and native pointer swipe-to-dismiss.
