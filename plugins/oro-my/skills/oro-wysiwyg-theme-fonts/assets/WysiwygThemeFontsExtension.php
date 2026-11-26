<?php

declare(strict_types=1);

namespace __NAMESPACE__\Form\Extension;

use Oro\Bundle\CMSBundle\Form\Type\WYSIWYGType;
use Oro\Component\Layout\Extension\Theme\Model\ThemeManagerInterface;
use Symfony\Component\Form\AbstractTypeExtension;
use Symfony\Component\OptionsResolver\Options;
use Symfony\Component\OptionsResolver\OptionsResolver;

/**
 * Offers the storefront theme's own fonts in the WYSIWYG editor's font-family picker.
 */
class WysiwygThemeFontsExtension extends AbstractTypeExtension
{
    public const string PLUGIN_NAME = 'theme-fonts';
    public const string PLUGIN_JS_MODULE = '__JS_ALIAS__/js/app/grapesjs/plugins/theme-fonts-plugin';

    /** The theme.yml `fonts:` key whose family becomes the picker's default value. */
    private const string DEFAULT_FONT_KEY = 'main';
    private const string GENERIC_FAMILY = 'sans-serif';

    public function __construct(
        private readonly ThemeManagerInterface $themeManager,
    ) {
    }

    #[\Override]
    public static function getExtendedTypes(): iterable
    {
        return [WYSIWYGType::class];
    }

    #[\Override]
    public function configureOptions(OptionsResolver $resolver): void
    {
        $resolver->addNormalizer(
            'builder_plugins',
            function (Options $options, array $builderPlugins): array {
                $themes = $options['page-component']['options']['themes'] ?? [];
                $builderPlugins[self::PLUGIN_NAME] = [
                    'jsmodule' => self::PLUGIN_JS_MODULE,
                    'activeTheme' => $this->getActiveThemeName($themes),
                    'themeFonts' => $this->buildThemeFonts($themes),
                ];

                return $builderPlugins;
            },
        );
    }

    private function getActiveThemeName(array $themes): ?string
    {
        foreach ($themes as $theme) {
            if (!empty($theme['active'])) {
                return $theme['name'];
            }
        }

        return null;
    }

    /**
     * @return array<string, array{default: ?string, options: list<array{id: string, label: string}>}>
     */
    private function buildThemeFonts(array $themes): array
    {
        $themeFonts = [];
        foreach ($themes as $theme) {
            $themeName = $theme['name'] ?? null;
            if (!$themeName || !$this->themeManager->hasTheme($themeName)) {
                continue;
            }

            $themeFonts[$themeName] = $this->buildFontOptions(
                $this->themeManager->getTheme($themeName)->getFonts(),
            );
        }

        return $themeFonts;
    }

    /**
     * @return array{default: ?string, options: list<array{id: string, label: string}>}
     */
    private function buildFontOptions(array $fonts): array
    {
        $default = null;
        $options = [];
        foreach ($fonts as $key => $font) {
            $family = $font['family'] ?? null;
            if (!$family) {
                continue;
            }

            $value = sprintf('"%s", %s', $family, self::GENERIC_FAMILY);
            $options[] = ['id' => $value, 'label' => $family];
            if (self::DEFAULT_FONT_KEY === $key) {
                $default = $value;
            }
        }

        return ['default' => $default, 'options' => $options];
    }
}
