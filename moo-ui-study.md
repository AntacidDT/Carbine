# Moo UI study — a target language for Carbine's UI system

Sources: <https://ui.wpmoo.org> and <https://github.com/wpmoo-org/ui> (MIT).

## What it is

Moo UI is **Bootstrap 5.3-native**: "Bootstrap markup, shadcn feel." It keeps
Bootstrap classes, `data-bs-*` behaviour, CSS variables and JS plugins as the
public contract, then retunes the visual layer toward modern SaaS screens. It is
CSS-first and server-rendered first; no React/Tailwind/Radix runtime. Optional
ESM modules fill only documented Bootstrap gaps (Combobox, Sidebar, Sheets,
Floating Panel, Overlay Scrollbar, Consent, Password Requirements, Image
Gallery).

The lesson for Carbine: **a component system can be a skin + composition layer
over primitives the engine already owns**. We do not need HTML; we need the
same separation of tokens, primitives, states and composed widgets.

## Visual language

- Calm, restrained, product-like: compact controls, quiet cards, predictable
  overlays, readable forms, data-heavy screens.
- Runtime CSS variables organised as semantic tokens:
  `--moo-surface`, `--moo-muted-surface`, `--moo-border`, `--moo-primary`,
  `--moo-foreground`, `--moo-muted-foreground`, `--moo-ring`, plus destructive,
  warning, success, info surfaces.
- Dark defaults are zinc-derived: surface `#0a0a0a`, muted surface `#27272a`,
  border `#3f3f46`, foreground `#fafafa`, muted foreground `#a1a1aa`,
  destructive `#ff6467`, sidebar `#1c1c1f`. Brand colour is selectable at
  runtime, including Orange.
- Geometry: base radius `0.5rem`, small `0.375rem`, large `0.625rem`;
  quiet shadows (`0 1px 2px`, `0 1px 3px`, `0 10px 15px`); focus ring 2 px,
  3 px on form fields; buttons ~32 px high at 14 px/500 text; sidebar 16 rem
  with a 3 rem icon rail.
- Motion is small and deliberate: ~150 ms popovers/tooltips, ~300 ms overlays.
- Scope boundary `.moo-ui` allows gradual adoption inside an existing theme.

## Component catalogue (48)

Accordion, Alert, Alert Dialog, Avatar, Badge, Breadcrumb, Button, Button Group,
Card, Chart, Checkbox, Close Button, Collapsible, Combobox, Context Menu, Data
Table, Date Picker, Dialog, Dropdown Menu, Empty, Field, Form, Input, Input
Group, Item, Kbd, Menubar, Native Select, Navigation, Pagination, Popover,
Progress, Radio Group, Separator, Sheet, Sidebar, Skeleton, Slider, Spinner,
Switch, Table, Table of Contents, Tabs, Textarea, Toast, Toggle Group, Tooltip,
Typography.

Blocks compose these into sidebar shells, consent cards, galleries, video
dialogs and release-review queues.

## Mapping onto Carbine's UI primitives

Carbine currently has pixels-and-text primitives:

- shapes: `square`, `rectangle`, `triangle`, `hexagon`, `circle`, `image`, `video`
- shape fields: `position`, `size`, `color`, `transparent`, `corner`, `outline`, `visible`
- `Text`: SDF glyphs (ASCII + Latin-1), `content`, `size`, `color`, `outline`,
  `wordWrap`, `width`, `position`

A Moo-like layer therefore needs four things above those primitives:

1. **Tokens** — semantic colours, radii, spacing, type scale and state colours,
   with a light/dark switch. One module owns all literal values.
2. **Stateful primitives** — `Box`, `Label`, `Icon`, `Button`, `Input`,
   `Checkbox`, `Switch`, `Slider`, `Tabs`, `Separator`, `Badge`, `Card`,
   `Tooltip`. Each composites shapes + text and implements hover / pressed /
   focused / disabled / selected states from the existing input API.
3. **Layout** — `Row`, `Column`, `Stack`, padding and alignment, expressed as
   pixel rectangles over the existing absolute coordinates. No CSS engine.
4. **Overlays** — `Popover`, `Dropdown`, `ContextMenu`, `Dialog`, `Sheet`,
   `Toast`, `Combobox`, plus composed blocks like an App shell / Sidebar and a
   Data Table.

## Constraints to design around

- SDF text is ASCII + Latin-1: icons need a packed `.ktx2` atlas rather than
  Unicode glyphs if we want Moo's stroke-icon look.
- Rounded corners exist (`corner`), but arbitrary clipping and shadows do not;
  shadows can be faked with offset translucent shapes.
- Hit-testing, focus and keyboard navigation are not in the core UI node yet;
  they belong in the widget layer or a future native UI system.
- Keep dogfooding: every widget constructor builds `carbine.ui.new(...)` nodes
  and writes their public properties, exactly as a game script would.

## Suggested order

1. Token registry + `Box`/`Label`/`Button`.
2. Form controls and state machine (`Input`, `Checkbox`, `Switch`, `Slider`).
3. Layout containers and scroll areas.
4. Tabs/Card/Separator/Badge/Tooltip.
5. Overlays and keyboard focus.
6. Blocks (Sidebar/App shell, Data Table).

## Semantic text colors in Enginebay

Normal text is the surface foreground; warning uses orange, error uses red and
success uses a Bambu-style green. Outlines follow the glyph: a Text node now has
`outlineColor`, so a bright glyph gets a darker edge of its own hue instead of a
fixed black one. Orange is an accent for state, never chrome.

## Current Enginebay layout (from the supplied wireframe)

Light/dark mode uses Moo-style semantic tokens; the top-bar toggle rotates a
hand-drawn sun/moon while an alpha-masked circular reveal grows out of the
button with eased motion, showing the old theme outside the circle until it is
fully covered.
Typography is IBM Plex Sans (10 pt) with IBM Plex Mono for numbers and code —
a Google Fonts pairing already installed locally, chosen over a heavier display
face. Top bar with File/Edit/Tools; one big viewport; right column split into
Hierarchy (scene tree) and a Side Window with a selector box choosing what it
shows (Properties / Procedural / Modifiers / etc.); bottom dock with Terminal,
REPL, Output and Usage tabs. Style tokens come from Moo UI, not its HTML.

## Porting matrix for the components you named

Legend: **P** pure primitives, **S** needs a state machine, **L** needs layout,
**I** needs an icon atlas (SDF text is ASCII/Latin-1 only), **K** needs keyboard
focus/routing.

| Component | Built from | Needs | Notes |
|---|---|---|---|
| Card | rounded Box + Text + Separator | P, L | Header/body/footer are rows; shadow faked with an offset translucent box. |
| Breadcrumb | Row of Text + `>` separators | P, L, K | Ancestors are buttons; current crumb is muted text. |
| Accordion | Stack of header Buttons + collapsible bodies | P, S, L, I | Arrow via tiny `.ktx2` icon; body toggled with `visible`. |
| Collapsible | same as Accordion without the heading row | P, S, L | Accordion is a stack of these. |
| Checkbox | small rounded Box + outline + two thin boxes for the tick + Text label | P, S, K | States: unchecked / checked / indeterminate / disabled. |
| Radio Group | circle outline + filled dot + Text, grouped by an exclusive manager | P, S, K | Group owns selection, not the individual button. |
| Dropdown Menu | Button + Popover Box + Item rows + Separator | P, S, L, I, K | Root owns open/close and keyboard navigation. |
| Combobox | Input + Dropdown list + filter + selection chip | P, S, L, I, K | Hardest of the named set: text entry, filtering, arrow keys. |
| DataTable | Column/Row grid of Boxes, Text, Checkbox, sort headers | P, S, L, I, K | Start with static rows; virtualise before large scenes. |
| Chart | bars from rectangles, lines from many small rectangles, or a generated `.ktx2` | P, L | Static charts as packed images; live charts drawn from shapes. |
| Tabs | Toggle Group of buttons + one visible panel | P, S, L, K | Basis for Properties/Inspector. |
| Tooltip | Text on a rounded Box, anchored to a control | P, L | Show on hover/focus, hide on leave/escape. |

## Recommended first slice

Card, Breadcrumb, Checkbox and Radio Group are cheap and teach the token/layout
layer. Then Collapsible → Accordion → Tabs. Dropdown Menu and Combobox come next
because they force real focus and keyboard handling. DataTable and Chart last,
since they depend on everything before them.
