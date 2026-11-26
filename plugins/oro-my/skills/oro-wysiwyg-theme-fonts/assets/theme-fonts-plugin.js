import GrapesJS from 'grapesjs';

const SECTOR_ID = 'typography';
const PROPERTY_NAME = 'font-family';

/**
 * Puts the active storefront theme's fonts on top of the editor's font-family list and makes the
 * theme's main font the default, so the picker matches what the storefront actually renders.
 */
export default GrapesJS.plugins.add('theme-fonts', (editor, {activeTheme = null, themeFonts = {}} = {}) => {
    let builtInOptions = null;
    let builtInDefault = null;

    const applyThemeFonts = themeName => {
        const property = editor.StyleManager.getProperty(SECTOR_ID, PROPERTY_NAME);

        if (!property) {
            return;
        }

        if (builtInOptions === null) {
            builtInOptions = property.getOptions();
            builtInDefault = property.get('default');
        }

        const {default: themeDefault = null, options: themeOptions = []} = themeFonts[themeName] || {};
        const themeIds = new Set(themeOptions.map(({id}) => id));

        property.set('default', themeDefault ?? builtInDefault);
        property.setOptions([
            ...themeOptions,
            ...builtInOptions.filter(option => !themeIds.has(property.getOptionId(option)))
        ]);
    };

    editor.on('load', () => applyThemeFonts(activeTheme));
    editor.on('changeTheme', themeName => applyThemeFonts(themeName));
});
