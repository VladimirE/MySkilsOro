# OroCommerce skills for Claude Code

A Claude Code plugin marketplace with skills for OroCommerce 7.0 storefront and theme work.

## Install

```
/plugin marketplace add VladimirE/MySkilsOro
/plugin install oro-my@vlad-oro
```

## Skills (`oro-my` plugin)

| Skill | What it does |
|---|---|
| `orodc-access` | Browser (playwright-cli) and database access for OroCommerce projects running under OroDC / Docker. |
| `oro-scss-strict` | Webpack SCSS warning policy: mutes vendor noise, fails the build on unknown theme variables, keeps `--watch` alive. |
| `oro-cms-responsive-images` | Measures image slots on CMS pages and writes `<picture>` markup with WebP @1x/@2x per breakpoint. |
| `oro-upgrade-image-sizes` | Before an upgrade goes live: which product image sizes changed (filter hash before vs after) and the `resize-all` commands that pre-warm only those. |
| `oro-wysiwyg-theme-fonts` | Puts the storefront theme fonts into the back-office WYSIWYG (GrapesJS) font picker. |
| `oro-theme-sticky-header-option` | A "Sticky Header" theme option that keeps the storefront header pinned. |
| `oro-backoffice-sidebar-color` | A per-instance back-office sidebar color, so stage / UAT / production look different. |
| `brand-assets` | Finds, verifies and prepares a brand's logo and favicon set (finds an original first, vectorizes last). |

Each skill's `SKILL.md` describes its steps, placeholders and verification. No skill edits `vendor/`.

Some skills mention optional companion skills (for example a browser-testing skill); they work without them.

## License

MIT, see [LICENSE](LICENSE).
