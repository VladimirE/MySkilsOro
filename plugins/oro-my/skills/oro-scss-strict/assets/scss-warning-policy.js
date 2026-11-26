/**
 * SCSS warning policy for OroCommerce webpack builds.
 *
 * Fixes three things about the stock Oro asset pipeline:
 *
 *   1. Oro's default webpack `stats` sets `warnings: false`, so SCSS warnings are invisible
 *      unless the build runs with -v — and with -v they are buried under hundreds of vendor
 *      deprecation warnings from @oroinc/bootstrap and friends.
 *
 *   2. Oro's SCSS lookup helpers (`get-color`, `get-font-name`, `get-font-weight`, `spacing`)
 *      return `null` and only `@warn` when the key does not exist. Sass drops a `prop: null`
 *      declaration silently, so a typo in a variable name compiles green and simply produces
 *      no CSS. Nothing ever fails.
 *
 *   3. Oro's error handler calls `process.exit(1)` on the first compilation that reports
 *      errors, which kills `--watch` outright.
 *
 * Policy installed here:
 *   - warnings raised from vendor code are dropped;
 *   - warnings raised from our own SCSS are always shown, whatever the verbosity;
 *   - "not found" warnings from our own SCSS are reported as build errors;
 *   - the watcher survives those errors and recompiles once the file is fixed.
 *
 * Usage in webpack.config.js:
 *
 *     const OroConfig = require('@oroinc/oro-webpack-config-builder');
 *     const applyScssWarningPolicy = require('./build/scss-warning-policy');
 *
 *     OroConfig
 *         .enableLayoutThemes()
 *         .setPublicPath('public/')
 *         .setCachePath('var/cache');
 *
 *     module.exports = applyScssWarningPolicy(OroConfig, {own: ['acme', 'b2bcode']});
 *
 * Environment overrides:
 *   ORO_SCSS_STRICT=0       — report own "not found" as a warning instead of an error
 *   ORO_SCSS_VENDOR_WARN=1  — stop muting vendor warnings
 */

/** Messages Oro's own SCSS helpers emit when a lookup key does not exist. */
const DEFAULT_MISSING_KEY = [
    /Color not found/i,
    /Font not found/i,
    /Font weight value not found/i,
    /No multiplier found for/i,
    /not found/i
];

/**
 * Builds the regexp that tells our SCSS apart from a vendor package's, from the bundle-name
 * prefixes of the project's own bundles (`AcmeFooBundle` is served as `bundles/acmefoo/`).
 */
const buildOwnCodeMatcher = own => {
    const alternatives = own.map(prefix => prefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');

    return new RegExp(`(^|[\\\\/])(src[\\\\/]|bundles[\\\\/](${alternatives})[a-z0-9]*[\\\\/])`, 'i');
};

const readStack = loggerOptions =>
    loggerOptions.stack && loggerOptions.stack !== 'null' ? loggerOptions.stack : '';

const formatReport = (message, loggerOptions) => {
    const span = loggerOptions.span;
    const stack = readStack(loggerOptions);
    let text = '';

    if (span) {
        text += `on line ${span.start.line}, column ${span.start.column} of ${span.url || '-'}:\n`;
    }

    text += message;

    if (span && span.context) {
        text += `\n\n${span.start.line} | ${span.context}`;
    }

    if (stack) {
        text += `\n\n${stack}`;
    }

    return text;
};

/**
 * Replaces sass-loader's default logger.
 *
 * - Reports through `emitError` rather than by throwing: a throw aborts the sass compile before
 *   sass-loader can register the `@import`ed files as webpack dependencies, and the watcher then
 *   stops reacting to edits in those files until it is restarted.
 */
const createSassLogger = (loaderContext, policy) => ({
    debug(message) {
        loaderContext.getLogger('sass-loader').debug(message);
    },
    warn(message, loggerOptions) {
        const span = loggerOptions.span;
        const where = `${span && span.url ? span.url : ''}\n${readStack(loggerOptions)}`;
        const own = policy.ownCode.test(where);

        if (!own && !policy.keepVendorWarnings) {
            return;
        }

        const fatal = own && policy.strict && policy.missingKey.some(pattern => pattern.test(message));
        const report = new Error(formatReport(fatal ? `SCSS lookup failed — ${message}` : message, loggerOptions));

        report.name = fatal ? 'SassLookupError' : 'SassWarning';
        report.stack = null;

        if (fatal) {
            loaderContext.emitError(report);
        } else {
            loaderContext.emitWarning(report);
        }
    }
});

/** Walks module.rules and installs the logger on every sass-loader entry. */
const patchSassLoader = (rules, policy) => {
    if (!Array.isArray(rules)) {
        return;
    }

    rules.forEach(rule => {
        if (!rule || typeof rule !== 'object') {
            return;
        }

        patchSassLoader(rule.use, policy);
        patchSassLoader(rule.oneOf, policy);
        patchSassLoader(rule.rules, policy);

        const loader = rule.loader;

        if (typeof loader !== 'string' || !/(^|[\\/])sass-loader([\\/]|$)/.test(loader)) {
            return;
        }

        const options = rule.options || (rule.options = {});
        const sassOptions = options.sassOptions || {};

        options.sassOptions = loaderContext => ({
            ...(typeof sassOptions === 'function' ? sassOptions(loaderContext) : sassOptions),
            logger: createSassLogger(loaderContext, policy)
        });
    });
};

/**
 * @param {Object} OroConfig the @oroinc/oro-webpack-config-builder singleton, already configured
 * @param {Object} options
 * @param {string[]} options.own bundle-name prefixes of this project's own bundles
 * @param {RegExp[]} [options.missingKey] override the "key does not exist" message patterns
 * @param {boolean} [options.strict] turn own "not found" warnings into errors (default true)
 * @returns {Function} the webpack config factory to export from webpack.config.js
 */
module.exports = function applyScssWarningPolicy(OroConfig, options = {}) {
    const own = options.own || [];

    if (own.length === 0) {
        // Without this the matcher would treat every file as vendor code and mute everything —
        // a silent no-op is the one failure mode of this module that looks like success.
        throw new Error(
            'applyScssWarningPolicy: `own` must list this project\'s bundle-name prefixes, ' +
            'e.g. {own: [\'acme\']} for AcmeFooBundle served as bundles/acmefoo/.'
        );
    }

    const policy = {
        ownCode: buildOwnCodeMatcher(own),
        missingKey: options.missingKey || DEFAULT_MISSING_KEY,
        strict: options.strict !== undefined ? options.strict : process.env.ORO_SCSS_STRICT !== '0',
        keepVendorWarnings: process.env.ORO_SCSS_VENDOR_WARN === '1'
    };

    const buildOroWebpackConfig = OroConfig.getWebpackConfig();

    return (env = {}, args = {}) => {
        // Oro's error handler calls process.exit(1) as soon as a compilation reports errors
        // (@oroinc/oro-webpack-config-builder/error-handler.js -> onBuildComplete). Under --watch
        // that kills the watcher on the first broken SCSS file and it never comes back. Keep the
        // process alive while watching; one-off builds still exit non-zero, which is what CI and
        // oro:assets:build rely on.
        if (env.WEBPACK_WATCH || args.watch) {
            OroConfig.errorHandler.onBuildComplete = () => {};
        }

        const configs = buildOroWebpackConfig(env, args);

        configs.forEach(config => {
            patchSassLoader(config.module && config.module.rules, policy);

            // Own warnings must be visible without -v, now that vendor noise is gone.
            if (config.stats && typeof config.stats === 'object') {
                config.stats.warnings = true;
            }
        });

        return configs;
    };
};
