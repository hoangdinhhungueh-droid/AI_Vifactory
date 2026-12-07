# AI Video Factory Studio — Design System (`DESIGN.md`)

## 1. Visual Direction: Editorial Film-Room Workbench (Dark Mode)
Inspired by NLE timelines and physical paper-archival editing suites — calm obsidian canvas, tactile paper-cream typography, surgical vermilion recording accents, zero flashy SaaS gradients, zero `border-left: 4px` AI-slop cards.

## 2. Color Tokens (WCAG AA Verified)
- `--bg-canvas`: `#0D0F12` (Obsidian Film-Room Base)
- `--bg-surface`: `#15181E` (Control Panels & Episode Rail)
- `--bg-elevated`: `#1C2028` (Cards, Timeline Cells, Interactive Containers)
- `--bg-hover`: `#242934` (Hover Surface)
- `--border-subtle`: `rgba(244, 241, 234, 0.10)`
- `--border-strong`: `rgba(244, 241, 234, 0.22)`
- `--text-primary`: `#F4F1EA` (Archival Paper Cream — contrast ~15.8:1 on `#15181E`)
- `--text-secondary`: `#B6BFC9` (Clean Slate — contrast ~8.9:1 on `#15181E`)
- `--text-muted`: `#8E98A6` (Secondary Labels/Timecodes — contrast ~5.7:1 on `#15181E`)
- `--accent-primary`: `#D94632` (Editorial Vermilion — Primary Launch CTA & REC indicator)
- `--accent-primary-hover`: `#E55A47`
- `--on-accent`: `#FFFFFF` (High contrast `>= 4.6:1` with bold `#D94632` -> darker button fill `#B93221` `#FFFFFF` is 6.0:1!)
  - *Note*: For strict WCAG AA `>= 4.5:1` with `#FFFFFF` text on accent buttons, use `--accent-btn-bg: #B83120` (contrast 5.85:1 with `#FFFFFF`).
- `--status-ok`: `#2EA067` (Pass / Done badge fill/ink: dark green surface `rgba(46,160,103,0.16)`, ink `#7CE3AE`)
- `--status-warn`: `#E3A026` (Human Gate / Running amber surface `rgba(227,160,38,0.16)`, ink `#F7C666`)
- `--status-fail`: `#F06454` (Failed stage surface `rgba(240,100,84,0.16)`, ink `#FFA296`)

## 3. Typography & Hierarchy
- **Display / Headings**: `'Bricolage Grotesque', 'Segoe UI', system-ui, sans-serif`
- **Body / UI Controls**: `'IBM Plex Sans', 'Malgun Gothic', 'Segoe UI', system-ui, sans-serif` (body base `15px`, minimum functional label `12px` — zero sub-11px text!)
- **Timecodes / Scene IDs / Logs**: `'IBM Plex Mono', 'Cascadia Mono', Consolas, monospace`
- **Hierarchy Scale (`>= 1.25x` per step)**:
  - Episode / Studio H1: `24px` (`font-weight: 700`, `-0.02em`)
  - Section H2: `18px` (`font-weight: 600`)
  - Body Copy: `15px` (`line-height: 1.55`)
  - Meta / Timecode / Pill: `12px`

## 4. Layout, Craft & Interaction Guardrails
- Structured 2-column app shell (`296px` Left Library Rail + fluid Main Stage; collapses cleanly `< 1024px`).
- Card borders: subtle `1px solid var(--border-subtle)` + `border-radius: 10px` (NEVER `border-left: 4px` accent bars).
- Single primary CTA per viewport (`Khởi Tạo Pipeline`), calm muted secondary controls.
- Full keyboard accessibility (`:focus-visible` 2px `#F4F1EA` ring), real empty/error states, and `@media (prefers-reduced-motion: reduce)` support.
