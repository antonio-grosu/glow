# GLOW design system

Tokens and shared components for every screen (US-27, US-28). See them all, in both festival skins, at
`http://127.0.0.1:5173/design.html` (`npm run dev`, dev server only; `?skin=nibiru` presets the skin).

## Rules

- Colours, font sizes, spacing, radii and durations come from `tokens.css`. It is the only file with raw colours or
  font sizes: `tokens.test.ts` fails on a hex colour or a pixel font size anywhere else in `web/src/design/`
  (the older screens in `web/src/e/` move over in FE-26 and FE-27).
- The skin is the `data-skin` attribute (`bp` or `nibiru`) on any ancestor; only the accent changes with it.
- Components import `components.css` themselves (which loads the tokens). A screen that uses only tokens imports
  `tokens.css`.

## Tokens

| Group | Tokens | Use |
| --- | --- | --- |
| Colour | `--color-bg` `#06070c` | the page |
| | `--color-surface` `#11131b` | cards, dialogs |
| | `--color-line` `#272b38` | dividers and card borders (decoration only) |
| | `--color-line-strong` `#646a7c` | borders of controls (inputs, secondary buttons): 3:1 against bg and surface |
| | `--color-text` `#eef0f7` | body text and headings |
| | `--color-muted` `#9097ab` | secondary text, hints, unselected tabs |
| | `--color-accent` / `--color-accent-ink` | the primary action, the selected tab, focus rings, the brand mark. Beach, Please! `#19ff3c` / `#021806`; NIBIRU `#ff5fb7` / `#2a0416`. Not for every border. |
| | `--color-success` `#4ad98a`, `--color-warning` `#f2b84b`, `--color-error` `#ff7a7a` | status text and badges |
| | `--color-scrim` | behind a dialog |
| Font | `--font-display` (Archivo) | headings |
| | `--font-text` (Space Grotesk) | everything else |
| | `--font-mono` (JetBrains Mono) | numbers and times only |
| Type scale | `--text-xs` 12 · `--text-sm` 14 · `--text-md` 16 · `--text-lg` 20 · `--text-xl` 28 · `--text-2xl` 40 (in rem) | `md` for body, `sm` for controls and hints, `xs` for badges; `lg` and up in the display font |
| | `--leading-tight` 1.15, `--leading-normal` 1.5 | headings, body |
| Spacing | `--space-1` 8 · `-2` 16 · `-3` 24 · `-4` 32 · `-6` 48 · `-8` 64 px; `--space-half` 4 px | the number is the multiple of 8 px; `half` only inside small things like badges |
| Radius | `--radius-sm` 6 · `-md` 10 · `-lg` 16 px · `--radius-full` | `md` controls, `lg` cards and dialogs, `full` badges |
| Size | `--target-min` 44 px | the smallest touch target |
| Shadow | `--shadow-float` | only on what floats (dialogs, menus) |
| Motion | `--duration-fast` 120 · `-base` 200 · `-slow` 360 ms, `--ease-out` | hover/focus, small changes, larger moves. All durations are 0 under `prefers-reduced-motion`. |

### Contrast (WCAG AA: 4.5:1 for text, 3:1 for control borders)

The neutrals are the same in both skins, so only the accent rows differ.

| Foreground | on `--color-bg` | on `--color-surface` |
| --- | --- | --- |
| `--color-text` | 17.7 | 16.3 |
| `--color-muted` | 6.9 | 6.4 |
| `--color-success` | 11.1 | 10.2 |
| `--color-warning` | 11.2 | 10.4 |
| `--color-error` | 8.0 | 7.3 |
| `--color-accent`, Beach, Please! | 14.8 | 13.6 |
| `--color-accent`, NIBIRU | 7.3 | 6.7 |
| `--color-line-strong` (border) | 3.7 | 3.4 |

`--color-accent-ink` on `--color-accent`: 13.6 (Beach, Please!), 6.7 (NIBIRU).

## Components

| Component | When to use it |
| --- | --- |
| `Button` `variant="primary"` | the one main action of a screen or dialog ("GLOW it", "Intră") |
| `Button` `variant="secondary"` | the other actions |
| `Button` `variant="quiet"` | low-key actions: "Anulează", "Înapoi". `type` is `button` unless you pass `submit`. |
| `Input` | every text field; `label` is required, `hint` explains, `error` marks the field invalid |
| `Select` | a drop-down choice (a festival, a status); `label` is required, the options are its children |
| `Card` | a plain panel instead of a HUD frame; `heading` names it for screen readers |
| `Table` | rows of the same facts (the team's shares, a dashboard's numbers); compact, with an optional `caption`. Number cells get `className="ds-num"`. |
| `Badge` | a short status next to a title or value: `neutral`, `accent`, `success`, `warning`, `error` |
| `SimulatedBadge` | next to every simulated value or panel (CLAUDE.md §4.5). Never write "simulat" by hand. |
| `Tabs` | switching between views of the same place (sign in / create account). The parent keeps the selected id and renders the selected view as children. Arrow keys, Home and End move between tabs. Not for navigation between pages. |
| `EmptyState` | a list or screen with nothing to show yet, or that could not load: a title, one line, one action |
| `Dialog` | a decision that blocks the page (confirm a delete, a perk unlocked). Escape closes it and focus returns to where it was; always give a closing button in `actions` too, because a phone has no Escape. |

`ds-num` (a class, not a component) sets a number or a time in the mono font with tabular figures, so columns of
numbers line up; use it on every number a staff member compares.

All interactive components are at least 44 px tall and show a focus ring in the skin's accent.
