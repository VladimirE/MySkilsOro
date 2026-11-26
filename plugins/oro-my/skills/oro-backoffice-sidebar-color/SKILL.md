---
name: oro-backoffice-sidebar-color
description: Use when OroCommerce instances (stage / dev / prod / UAT) look identical in the back-office and people act on the wrong one, or when asked for a "back-office sidebar color" / "instance color" / "environment color" setting. Adds a color picker to System Configuration → Commerce → Design → Theme (global scope only) and paints the admin main-menu sidebar with it at runtime — contrast-aware text and icons, active item kept readable, no asset rebuild per instance, no vendor edits.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob
---

# Back-office sidebar color per instance

## What Oro does out of the box (7.0)

The admin sidebar (`.main-menu-sided`, `UIBundle/Resources/public/css/scss/desktop/main-menu/main-menu-sided.scss`)
is painted from SCSS variables (`$menu-background-color`, `$primary-accent` for the icons, …) that compile to
**literal colors** — there is no CSS custom property and no setting to recolor it. Every instance of a project
looks the same, so a dev and a production back-office are told apart only by the URL.

A free-text "custom back-office CSS" textarea (what older projects did — e.g. an
`acme_theme.custom_backend_css` option) works, but it is raw CSS typed into production config: easy to break,
an injection surface, and nobody remembers the selectors.

## The approach

- **System config field** `<alias>.backoffice_sidebar_color` (`OroSimpleColorPickerType`, custom schema with
  preset environment colors + custom color + empty), declared in **both** `system_configuration.yml` and the
  bundle's `Configuration.php` (`SettingsBuilder::append()`), placed in a new group under
  `commerce → design → theme`, **only in the `system_configuration` tree** → global scope only (an instance
  property; organization/website trees are separate and are not touched).
- **Validation twice:** a `Regex` constraint on the form field, and the provider re-checks
  `^#[0-9a-fA-F]{6}$` before anything reaches the page (the value is printed into a `<style>`).
- **`BackofficeSidebarColorProvider`** returns `background` / `foreground` (white or `#181d27` by WCAG relative
  luminance) / `hover` (background mixed 15 % toward the foreground), or `null` when unset/invalid → stock look.
- **Twig function** `<prefix>_backoffice_sidebar_palette()` (service-subscriber extension, lazy).
- **`head_style` placeholder** → a template that prints a small `<style>` with three custom properties on
  `.main-menu-sided` and `!important` overrides for: sidebar/menu/header background, first-level text +
  icons, toggler, hover, and the **active section** (inverted tile: foreground background, background-colored
  text — like a selected item). Dropdown flyouts keep the stock white.

## Install

Placeholders in `assets/`: `__NAMESPACE__` (bundle namespace, e.g. `Acme\Bundle\ThemeBundle`),
`__ALIAS__` (the bundle's config root, e.g. `acme_theme` — the extension alias), `__PREFIX__` (Twig/translation
prefix, e.g. `acme`), `__TWIG_ALIAS__` (e.g. `AcmeTheme`).

**Step 1 — discover.** Pick the project bundle that owns back-office/theme tweaks. Read its
`DependencyInjection/Configuration.php` (root node name = `__ALIAS__`) and extension `load()`. If the bundle has
no `Configuration.php`, create one and make `load()` do what Oro bundles do:

```php
$config = $this->processConfiguration(new Configuration(), $configs);
$container->prependExtensionConfig($this->getAlias(), SettingsBuilder::getSettings($config));
```

If `getAlias()` differs from the root node, the setting silently never resolves — check
`bin/console debug:container --parameter=…` is not the test; `oro:config:get __ALIAS__.backoffice_sidebar_color`
is (it must not throw "unknown option").

**Step 2 — copy assets** (replace placeholders):

| asset | target |
|---|---|
| `BackofficeSidebarColorProvider.php` | `Provider/` |
| `BackofficeSidebarColorExtension.php` | `Twig/` |
| `backofficeSidebarColor.html.twig` | `Resources/views/Assets/` |
| `BackofficeSidebarColorProviderTest.php` | `Tests/Unit/Provider/` |

**Step 3 — `Configuration.php`** — add to the `SettingsBuilder::append()` array:

```php
'backoffice_sidebar_color' => ['value' => null],
```

**Step 4 — `Resources/config/oro/system_configuration.yml`** (merge if the file exists):

```yaml
system_configuration:
    groups:
        __PREFIX___backoffice_appearance:
            title: __PREFIX__.system_configuration.groups.backoffice_appearance.title
            description: __PREFIX__.system_configuration.groups.backoffice_appearance.description

    fields:
        __ALIAS__.backoffice_sidebar_color:
            data_type: string
            type: Oro\Bundle\FormBundle\Form\Type\OroSimpleColorPickerType
            search_type: text
            priority: 10
            options:
                label: __PREFIX__.system_configuration.fields.backoffice_sidebar_color.label
                tooltip: __PREFIX__.system_configuration.fields.backoffice_sidebar_color.tooltip
                required: false
                color_schema: custom
                # A map of color => label; a plain list renders blank swatches.
                colors:
                    '#1F5C99': 'Blue'
                    '#2E7D32': 'Green'
                    '#B26A00': 'Amber'
                    '#B3261E': 'Red'
                    '#5B2A86': 'Purple'
                    '#455A64': 'Slate'
                allow_empty_color: true
                empty_value: __PREFIX__.system_configuration.fields.backoffice_sidebar_color.empty
                allow_custom_color: true
                show_input_control: true
                constraints:
                    - Regex:
                        pattern: '/^#[0-9a-fA-F]{6}$/'
                        message: __PREFIX__.system_configuration.validation.backoffice_sidebar_color

    tree:
        system_configuration:
            commerce:
                children:
                    design:
                        children:
                            theme:
                                children:
                                    __PREFIX___backoffice_appearance:
                                        priority: -100
                                        children:
                                            - __ALIAS__.backoffice_sidebar_color
```

Only `system_configuration` — do **not** add it to `organization_configuration` / `website_configuration`.

**Step 5 — `Resources/config/oro/placeholders.yml`** (merge):

```yaml
placeholders:
    placeholders:
        head_style:
            items:
                __PREFIX___backoffice_sidebar_color:
                    order: 200
    items:
        __PREFIX___backoffice_sidebar_color:
            template: '@@__TWIG_ALIAS__/Assets/backofficeSidebarColor.html.twig'
```

**Step 6 — `services.yml`:**

```yaml
    __NAMESPACE__\Provider\BackofficeSidebarColorProvider:
        arguments: [ '@oro_config.global' ]

    __NAMESPACE__\Twig\BackofficeSidebarColorExtension:
        arguments: [ '@oro_platform.twig.service_locator' ]
        tags:
            - { name: twig.extension }
```

`oro_config.global` on purpose: the color describes the instance, not the user's organization.

**Step 7 — translations.** `messages.en.yml`:

```yaml
__PREFIX__:
    system_configuration:
        groups:
            backoffice_appearance:
                title: 'Back-Office Appearance'
                description: 'Tell instances apart: the back-office sidebar of this instance is painted in the color below. Leave it empty for the standard look.'
        fields:
            backoffice_sidebar_color:
                label: 'Back-Office Sidebar Color'
                tooltip: 'Background color of the back-office main menu on this instance only, e.g. blue for stage, green for dev, red for production. Text and icons switch between white and dark automatically.'
                empty: 'Standard look'
```

`validators.en.yml`:

```yaml
__PREFIX__:
    system_configuration:
        validation:
            backoffice_sidebar_color: 'Choose a color in the #RRGGBB format.'
```

Check the bundle's priority in `Resources/config/oro/bundles.yml` is not below the vendor bundles whose keys it
shares — new keys here are unique, so priority only matters if you also override vendor keys.

**Step 8 — build:** `cache:clear`, `oro:translation:load --languages=en --rebuild-cache`. No asset build — the
CSS is printed at runtime.

## Verify

1. `php bin/phpunit <bundle>/Tests/Unit/Provider/BackofficeSidebarColorProviderTest.php` — green.
2. **Field is there, global only.** `/admin/config/system/commerce/theme` shows the group
   "Back-Office Appearance" with the picker; the website and organization configuration pages for the same
   section do **not**.
3. **No-op first:** with the value empty, a back-office page source contains no `--instance-sidebar-bg`.
4. **Save a dark color** (`#1F5C99`) → reload: `getComputedStyle(document.querySelector('.main-menu-sided')).backgroundColor`
   is `rgb(31, 92, 153)`; a non-active `.title-level-1` and its `.menu-icon` are `rgb(255, 255, 255)`; the
   active section's `> a` has the white tile with blue text. Screenshot minimized **and** expanded sidebar
   (toggler at the bottom).
5. **Save a light color** (`#FFE800`) → text/icons `rgb(24, 29, 39)`.
6. **Denied path:** submit `red` or `#000000;}body{display:none}` (type into the picker's input, or POST) →
   form error, value not stored; if forced into `oro_config_value` via SQL, the page prints nothing (provider
   refuses it).
7. Leave the setting as the user wants it (empty on a shared demo).

## Gotchas

- `--include=*.scss` style globs fail in zsh; and on OroDC, run console commands with
  `docker exec -w <project> <fpm>` — host `php bin/console` has no DB.
- The placeholder `head_style` is back-office only — the storefront is not affected.
- Config cache: after editing `system_configuration.yml`, a missing `Configuration.php` key shows up as a
  cache-warm error, not a blank field.

## Upgrade fragility

Re-check on an Oro bump: the sidebar selectors (`.main-menu-sided`, `.nav-multilevel`, `.title-level-1`,
`.menu-icon`, `.dropdown-level-1.active`, `.main-menu-toggler`, `.main-menu__header`), the `head_style`
placeholder, the `commerce → design → theme` tree path, and `OroSimpleColorPickerType` options.
