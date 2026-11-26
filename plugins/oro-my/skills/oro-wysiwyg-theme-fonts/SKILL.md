---
name: oro-wysiwyg-theme-fonts
description: Use when the OroCommerce back-office WYSIWYG (GrapesJS) editor's Typography → Font picker shows only web-safe fonts with Arial as the default instead of the storefront theme's own fonts (Montserrat, Oswald, …), or when asked to "add our font to the WYSIWYG editor / landing page editor / GrapesJS". Wires the theme.yml `fonts:` of every storefront theme into the picker, makes the theme's `main` font the default, and follows the editor's theme switcher — via a WYSIWYGType form extension + builder plugin, no vendor edits.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob
---

# Theme fonts in the WYSIWYG (GrapesJS) font picker

Out of the box the picker does not know the storefront theme's fonts. The canvas already
*renders* text in the theme font (it loads the theme stylesheet), but Typography → Font says
**Arial** and offers only GrapesJS's built-in web-safe list. Content editors then "fix" text to
Arial by accident. This skill makes the picker match the theme.

Verified on OroCommerce 7.0 (GrapesJS 0.22.14).

## Why it is not there by default

- **The list is GrapesJS's own.** Oro's `CMSBundle/Resources/public/js/app/grapesjs/modules/style-manager-module.js`
  declares `font-family` with only a translated `name` — no `options`, no `default` — so GrapesJS's
  built-in list (Arial, Arial Black, Brush Script MT, … Verdana) and its Arial default apply.
- **Theme fonts stop at the storefront.** `theme.yml` → `fonts:` drives `@font-face` generation and
  preloading only. Nothing passes it to the editor.
- **There is no config switch.** Check the vendor file above for the current version before
  assuming this is still true — if Oro ever adds `options` there, this skill is obsolete.

## The extension point used

`WYSIWYGType` merges its `builder_plugins` option into the editor's `builderPlugins`, and the
editor component lazy-loads each plugin's `jsmodule`. Core uses exactly this for its own
`content-templates` plugin (`CMSBundle/Form/Extension/ContentTemplatesInWysiwygFormExtension.php`).
The active theme and the theme list come from core's `CMSBundle/Form/Extension/WYSIWYGTypeExtension`,
which sets `page-component.options.themes` (`[{name, label, stylesheet, active}]`).

So: a form type extension adds a `theme-fonts` builder plugin carrying, per theme, the font
options built from `ThemeManagerInterface::getTheme($name)->getFonts()`, plus the active theme name.
The JS plugin puts those options on top of the built-in list, sets `default` to the theme's
`main` font, and re-applies on the editor's `changeTheme` event.

## Install

**Step 1 — discover, don't guess.**

```bash
# bundle that owns the storefront theme (theme.yml lives in it)
find src -path '*/Resources/views/layouts/*/theme.yml' | head
# its namespace and its public alias (bundle name lowercased, "Bundle" dropped: AcmeThemeBundle -> acmetheme)
ls public/bundles | grep -v '^oro' | head
# what the theme declares
sed -n '/^fonts:/,/^[a-z_]*:/p' src/<…>/Resources/views/layouts/<theme>/theme.yml
```

The theme must have a `fonts:` key with a `main` entry. `ThemeManager` does **not** merge `fonts`
from the parent theme (only page templates are merged) — a child theme with no `fonts:` of its own
gets an empty list and the picker falls back to the built-in Arial default.

**Step 2 — copy the assets**, replacing the placeholders:

| Placeholder | Value | Example |
|---|---|---|
| `__NAMESPACE__` | the theme bundle's namespace | `Acme\Bundle\ThemeBundle` |
| `__JS_ALIAS__` | the bundle's public alias | `acmetheme` |

```bash
S=<skill-dir>/assets; B=src/<Vendor>/Bundle/<Name>Bundle
NS='Acme\\Bundle\\ThemeBundle'; ALIAS=acmetheme
mkdir -p $B/Form/Extension $B/Tests/Unit/Form/Extension $B/Resources/public/js/app/grapesjs/plugins $B/Resources/config/oro
sed "s/__NAMESPACE__/$NS/g; s/__JS_ALIAS__/$ALIAS/g" $S/WysiwygThemeFontsExtension.php     > $B/Form/Extension/WysiwygThemeFontsExtension.php
sed "s/__NAMESPACE__/$NS/g"                         $S/WysiwygThemeFontsExtensionTest.php > $B/Tests/Unit/Form/Extension/WysiwygThemeFontsExtensionTest.php
cp $S/theme-fonts-plugin.js $B/Resources/public/js/app/grapesjs/plugins/theme-fonts-plugin.js
```

The plugin name (`theme-fonts`) appears twice — `PLUGIN_NAME` in the PHP and the
`GrapesJS.plugins.add(...)` id in the JS. They must stay identical; rename both or neither.

**Step 3 — register the JS module** in `$B/Resources/config/oro/jsmodules.yml` (merge into the
existing file if there is one):

```yaml
dynamic-imports:
    wysiwyg_plugins:
        - <alias>/js/app/grapesjs/plugins/theme-fonts-plugin
```

**Step 4 — register the service** in the bundle's `services.yml` (explicit wiring; adapt to the
project's `_defaults`):

```yaml
    <Namespace>\Form\Extension\WysiwygThemeFontsExtension:
        arguments:
            - '@oro_layout.theme_manager'
        tags:
            - { name: form.type_extension }
```

**Step 5 — build.** `cache:clear`, then `oro:assets:install` (not `oro:assets:build` alone — it
compiles the stale `public/bundles` copy and misses the new JS file).

## Verify

**1. The extension is attached** (it is private, so `debug:container` without `--show-hidden`
reports "No services found" — that is not a failure):

```bash
bin/console debug:form 'Oro\Bundle\CMSBundle\Form\Type\WYSIWYGType' | grep -o 'WysiwygThemeFontsExtension'
```

**2. Unit tests pass** — `bin/phpunit -c ./ $B/Tests/Unit/Form` (7 tests). Run the project's
phpcs/phpstan too; Oro's ruleset wants a trailing comma on multi-line calls.

**3. In the browser** (Marketing → Landing Pages → Create):

- A multi-org install first shows an organization selector — press **Continue**.
- Open the **Content** tab and wait for `.gjs-frame`, then the Style Manager (brush) → **Typography**.
- Read the picker straight from the DOM — the Style Manager's sector state makes screenshots flaky:

```js
() => { const s = document.querySelector('.gjs-sm-property__font-family select');
        return [s.options[s.selectedIndex]?.textContent, [...s.options].map(o => o.textContent).slice(0, 4)]; }
```

Expect the theme fonts first and the `main` font selected, e.g.
`["Montserrat", ["Montserrat", "Oswald", "Arial", "Arial Black"]]`.

- **Theme switch (the trigger and the no-op).** The theme menu items carry `data-key="<theme name>"`;
  clicking the item's label text instead of the `[data-key]` element does nothing. Switch to another
  theme → its fonts replace ours; switch back → ours return, with no duplicates.

## Gotchas

- **Font values are `"<Family>", sans-serif`** (quoted family + generic fallback). Content saved with
  them renders correctly only where the theme's `@font-face` exists — i.e. on the storefront and in
  the editor canvas, which both load the theme CSS.
- **Stock `default` theme also lists an icon font** (`only-bullets`) under its `fonts:`. It shows up in
  the picker for that theme; harmless, filter it in `buildFontOptions()` if it bothers editors.
- **Docker volumes.** On OroDC the FPM container may run from a synced volume, not a bind mount. If a
  new file "is not picked up", check it exists inside the container before debugging the code.

## Upgrade fragility — re-check on every Oro bump

The skill rides on three non-contract details:

1. `WYSIWYGType`'s `builder_plugins` option and its merge into `builderPlugins`;
2. the editor's `changeTheme` event (`CMSBundle/.../controls/theme-selector-view.js` → `onClick`);
3. GrapesJS `PropertySelect` API: `getOptions()`, `setOptions()` (re-renders), `getOptionId()`, and
   the `default` attribute read by `getDefaultValue()`.

After an upgrade, re-run the browser check above. If the picker silently shows Arial again, start
with (3) — a GrapesJS bump is the most likely break.

## Related: editor CSS overriding the theme

Landing-page editor CSS is stored in `content_style` (and `*_style` WYSIWYG columns) under an
`#isolation-scope-<id>` prefix. That ID selector beats any theme rule, so a theme change "does
nothing" on pages whose editor CSS restyles the same element. Check the stored CSS before touching
specificity; the clean fix is removing the duplicated rules from the content (a data fixture with
scope-agnostic regexes, idempotent), not `!important` in the theme.
