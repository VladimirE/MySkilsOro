---
name: oro-scss-strict
description: Use when an OroCommerce SCSS change silently produces no CSS, when `oro:assets:build` stays green despite a wrong theme variable name, when the asset watcher dies or stops rebuilding after an error, or when the build output is drowned in vendor `lighten() is deprecated` warnings. Installs a webpack SCSS warning policy that mutes vendor noise, surfaces our own warnings without -v, turns unknown-key lookups into build errors, and keeps `--watch` alive across them.
allowed-tools: Read, Write, Edit, Bash
---

# Strict SCSS warnings for OroCommerce builds

A typo in an Oro theme variable name does not fail the build. It produces nothing, silently,
and you find out by looking at the page. This skill fixes that, plus the two build-pipeline
defects that make the fix awkward.

## The three root causes

**1. Unknown lookup keys are not errors.** Oro's SCSS helpers warn and return `null`
(`vendor/oro/platform/src/Oro/Bundle/UIBundle/Resources/public/default/scss/settings/_functions.scss`):

```scss
@function get-color($palette, $keys...) {
    $color-key: map.get($color-palette, $palette, $keys...);
    @if not $color-key or ... {
        @warn 'Color not found';
        @return null;          // not @error
    }
    ...
}
```

Sass drops a `prop: null` declaration entirely, so `color: get-color('primary', 'main-typo')`
compiles with exit code 0 and emits no CSS at all — the enclosing rule disappears too.
Same story for `get-font-name`, `get-font-weight` and `spacing`.

**2. Warnings are hidden by default.** Oro's webpack `stats` sets `warnings: false`
(`node_modules/@oroinc/oro-webpack-config-builder/oro-webpack-config.js`, `_getCommonWebpackConfig`).
`OroAssetsBuildCommand` only passes `stats=` from `-v` upward, so at normal verbosity nothing
reaches the console — and at `-v` you get hundreds of vendor deprecation warnings instead.

**3. Errors kill the watcher.** `error-handler.js` → `onBuildComplete()` calls `process.exit(1)`
the moment a compilation reports errors. Under `--watch` the watcher dies on the first broken
file and never comes back. Reproduce on a stock config with any real sass error — same result.

## Install

**Step 1** — copy the module into the project:

```bash
mkdir -p build
cp <skill-dir>/assets/scss-warning-policy.js build/scss-warning-policy.js
```

**Step 2** — rewrite `webpack.config.js`. Keep the project's own `OroConfig` setup lines
verbatim (they differ per project) and replace only the export:

```js
const OroConfig = require('@oroinc/oro-webpack-config-builder');
const applyScssWarningPolicy = require('./build/scss-warning-policy');

OroConfig
    .enableLayoutThemes()
    .setPublicPath('public/')
    .setCachePath('var/cache');

module.exports = applyScssWarningPolicy(OroConfig, {own: ['acme', 'b2bcode']});
```

## Getting `own` right — the one thing that must be adapted

`own` lists the **bundle-name prefixes** that separate this project's SCSS from vendor SCSS.
Oro serves `src/Acme/Bundle/FooBundle/Resources/public` as `public/bundles/acmefoo/`, so the
prefix is the vendor part of the namespace, lowercased.

Derive it, don't guess:

```bash
ls public/bundles | grep -v '^oro' | head -30
find src -name '*Bundle.php' | sed 's|src/\([^/]*\)/.*|\1|' | sort -u
```

Getting this wrong is the only failure mode that **looks like success**: every warning is then
classified as vendor and muted, so the build stays green and quiet exactly as before. The module
throws on an empty `own` for that reason, but it cannot detect a wrong prefix. Always run the
verification below after install.

## Escape hatches

| Variable | Effect |
|---|---|
| `ORO_SCSS_STRICT=0` | report own "not found" as a warning instead of an error |
| `ORO_SCSS_VENDOR_WARN=1` | stop muting vendor warnings |

`applyScssWarningPolicy` also accepts `{strict: false}` and `{missingKey: [/.../]}`.

## Verify — do not skip

Console commands run inside the app container on Docker-based projects; `bin/console` on the
host usually has no DB and does not know the custom themes.

**1. Green build is quiet.** Expect `compiled successfully`, with the vendor deprecation flood
gone (a real before/after on one project: 45 warnings → 0).

```bash
node node_modules/webpack/bin/webpack.js --env symfony=dev --env theme=<theme>
```

**2. A bad key fails.** Append to any SCSS file in one of the project's own bundles:

```scss
.strict-check { color: get-color('primary', 'no-such-key'); }
```

Expect `EXIT=1` and:

```
SCSS lookup failed — Color not found
...
bundles/<ownbundle>/.../<file>.scss NN:NN  @import
pellera theme compiled with 1 error
[ERROR] Assets build failed.
```

If it still compiles successfully, `own` does not match — go back and fix it.

**3. The watcher survives and recovers.** With the bad key still in place:

```bash
node node_modules/webpack/bin/webpack.js --env symfony=dev --env theme=<theme> --watch
```

It must report the error and **stay running**. Remove the bad rule while it watches; it must
recompile on its own:

```
compiled with 1 error in 4705 ms
compiled successfully in 2108 ms
```

A watcher that reports the error but never rebuilds afterwards is the symptom of reporting via
`throw` instead of `emitError` — see below.

## Why `emitError`, not `throw`

Throwing from the sass logger aborts the compile before sass-loader registers the `@import`ed
files as webpack dependencies. The watcher then stays alive but watches only the generated entry
file, so edits to any partial are invisible and it never rebuilds. `emitError` lets the compile
finish, keeps the dependency graph intact, and still puts the error in `compilation.errors` —
so one-off builds and CI still exit 1. Do not "simplify" this back to a throw.

## Version prerequisites

Verified on `@oroinc/oro-webpack-config-builder` 7.0.5, `sass-loader` 16.0.7, `sass` 1.98.0,
`webpack` 5.98.0 (OroCommerce 7.0). Two dependencies to check before porting to an older Oro:

- **Modern sass API.** `sass-loader/dist/index.js` falls back to the legacy API when the sass
  implementation has no `compileStringAsync`, and the legacy API ignores `logger` — the whole
  policy would then be a silent no-op.
- **`OroConfig.errorHandler`** must be a public property of the builder singleton, otherwise the
  watch-survival part throws at config load.

## Known cosmetic limitation

`stats.errorDetails: false` / `errorStack: false` have no effect on these particular errors, so
webpack still prints its own stack under the message. The useful part is the first few lines,
which name the file and line in the project's own SCSS.
