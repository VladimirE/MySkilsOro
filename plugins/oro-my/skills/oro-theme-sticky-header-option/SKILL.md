---
name: oro-theme-sticky-header-option
description: Use when the OroCommerce storefront header disappears while scrolling down (rolls up / slides out) and should stay pinned, or when asked for a "Sticky Header" switch in the back-office Theme Configuration (Header section, right after Top Navigation Menu). Adds a checkbox theme option, a layout update that puts a modifier class on page_header, and a small SCSS override that neutralises Oro's two hide-on-scroll mechanisms — default on, no template override, no vendor edits.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob
---

# "Sticky Header" theme configuration option

## What Oro does out of the box (7.0)

The header (`page_header` block) is already `position: sticky` (`.page-header.sticky.sticky--top`,
`FrontendBundle/Resources/views/layouts/default/page/layout.html.twig` → `_page_header_widget`), but
`FrontendBundle/Resources/public/default/scss/components/page-header.scss` **hides it while scrolling
down**, two ways:

1. **Standalone main menu and no other sticky panel on the page** (typical homepage):
   `.page-header--standalone-main-menu:not(:has(~ .page-main .sticky, :hover, [aria-expanded='true']))`
   sets `--sticky-position-top-offset: calc(var(--sticky-page-header-element-height) * -1)` → `top`
   equals minus the header height; it returns only on `.scroll-up`.
2. **Other sticky panels exist** (PLP toolbar, etc.): `.page-header.in-sticky.scroll-down:not(:has([aria-expanded='true']))`
   gets `transform: translateY(calc(var(--group-offset-y) * -1))` — the whole header slides out.

There is **no theme option** for this (Header section has promotional content, menus, quick links,
switchers, standalone menu, search on small screens).

## The approach

- **Option:** `header.sticky_header`, `type: checkbox`, `default: checked`. Saved configurations that
  predate the option still get the default — `ThemeBundle\Provider\ThemeConfigurationProvider::loadDefaultDefinedOptions()`
  fills missing keys from theme.yml and casts checkbox `'checked'` to `true`. No data migration needed.
- **Layout update** (`@appendOption` on `page_header` `attr.class`) adds `page-header--always-sticky`
  when `data["theme_configuration"].getThemeConfigurationOption("header__sticky_header")` is true — the
  same expression style core uses for `customer_user_dashboard__*` options.
- **SCSS** scoped to that class repeats the two vendor selectors' shape (so specificity matches and our
  later rule wins) and resets them: `--sticky-position-top-offset: 0` and `transform: none`.
  Everything else of Oro's sticky logic (z-index, sentinel, shadows, other sticky panels stacking
  under the header) stays.

## Install

**Step 1 — discover.**

```bash
find src -path '*/Resources/views/layouts/*/theme.yml'      # the storefront theme + its bundle
sed -n '/^configuration:/,$p' src/<…>/layouts/<theme>/theme.yml | grep -n "header:\|top_navigation_menu:"
```

**Position "after Top Navigation Menu" needs the theme to declare the `header` section itself.** Options
render in theme.yml order. If the child theme already redeclares `configuration.sections.header` (copy of
the parent's), insert the option right after `top_navigation_menu`. If it does not, copy the parent's
`header` section from `FrontendBundle/Resources/views/layouts/default/theme.yml` first — **verify on the
edit page** that no parent header option disappeared (section merging between parent and child was not
re-checked for this skill).

**Step 2 — theme.yml** (after `top_navigation_menu`):

```yaml
                sticky_header:
                    label: '<prefix>.theme.configuration.header.sticky_header.label'
                    type: checkbox
                    default: checked
                    options:
                        tooltip: '<prefix>.theme.configuration.header.sticky_header.tooltip'
```

**Step 3 — layout update** → `Resources/views/layouts/<theme>/page/page_header.yml` from
`assets/page_header.yml` (no placeholders). If the theme already has a `page/*.yml` touching
`page_header`, merge the action into it.

**Step 4 — SCSS** → `Resources/public/<theme>/scss/components/page-header.scss` from
`assets/page-header.scss` (replace `__THEME__` in the `@theme` header), and `@import 'components/page-header';`
in the theme's entry (`styles.scss` or whatever `config/assets.yml` → `styles` lists).

**Step 5 — translations** (`messages.en.yml`):

```yaml
<prefix>:
    theme:
        configuration:
            header:
                sticky_header:
                    label: 'Sticky Header'
                    tooltip: 'Keep the header visible at the top of the page while scrolling. When disabled, the header hides on scroll down and reappears on scroll up.'
```

**Step 6 — build:** `cache:clear`, `oro:translation:load --languages=en --rebuild-cache`,
`oro:assets:install`.

## Verify

1. **Class is rendered** (default on, before anyone saves the config):

```bash
curl -sk https://<host>/ | grep -o 'class="[^"]*page-header sticky[^"]*"'
# → class="page-header--always-sticky page-header sticky sticky--top page-header--standalone-main-menu"
```

2. **Behaviour, desktop 1280 and mobile 390, on a page without other sticky panels (home), with them
   (PLP) and a PDP.** Scroll with `page.mouse.wheel` (not `scrollTo`, which fires no direction), then read
   `.page-header` → `getBoundingClientRect().top` must be `0`, computed `top: 0px`, `transform: none`.
   Headless scrolling may never add `.scroll-down`; force it to test rule 2:
   `h.classList.add('in-sticky','scroll-down')` → `getComputedStyle(h).transform === 'none'`.
   On PLP the sticky toolbar must sit right under the header (its top = header bottom), not over it.

3. **Option position and the no-op.** System → Theme Configurations → Edit:
   `[...document.querySelectorAll('[name*="[configuration][header__"]')].map(e => e.name)` lists
   `header__sticky_header` right after `header__top_navigation_menu`, checked. Uncheck → Save → the
   class is gone (stock roll-up behaviour back). Re-check → Save → class back. Leave it as you found it.

## Gotchas

- In a shell `playwright-cli eval "…[name$=…]…"` — `$` inside double quotes is eaten by the shell and the
  selector breaks *after* the following Save already ran. Use single-quoted JS or `.endsWith()`.
- On OroDC the FPM container may build into its own volume: a host-side `grep` of
  `public/build/...css` can show the old file. Check inside the container / in the served page.
- A permanently pinned header costs vertical space on phones (72px on one project). If only desktop should
  pin, wrap the SCSS in the theme's desktop breakpoint mixin.

## Upgrade fragility

Re-check on an Oro bump: both vendor selectors in `page-header.scss` (if Oro reshapes them, ours stop
matching and the header hides again — silently), the `--sticky-position-top-offset` variable name,
the `page_header` block id, and the `header__<option>` key format.
