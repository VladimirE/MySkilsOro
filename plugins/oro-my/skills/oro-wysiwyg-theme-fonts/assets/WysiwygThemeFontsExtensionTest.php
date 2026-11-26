<?php

declare(strict_types=1);

namespace __NAMESPACE__\Tests\Unit\Form\Extension;

use Oro\Bundle\CMSBundle\Form\Type\WYSIWYGType;
use Oro\Component\Layout\Extension\Theme\Model\Theme;
use Oro\Component\Layout\Extension\Theme\Model\ThemeManagerInterface;
use PHPUnit\Framework\MockObject\MockObject;
use PHPUnit\Framework\TestCase;
use Symfony\Component\OptionsResolver\OptionsResolver;
use __NAMESPACE__\Form\Extension\WysiwygThemeFontsExtension;

class WysiwygThemeFontsExtensionTest extends TestCase
{
    private ThemeManagerInterface&MockObject $themeManager;
    private WysiwygThemeFontsExtension $extension;

    #[\Override]
    protected function setUp(): void
    {
        $this->themeManager = $this->createMock(ThemeManagerInterface::class);
        $this->extension = new WysiwygThemeFontsExtension($this->themeManager);
    }

    public function testExtendsWysiwygType(): void
    {
        self::assertSame([WYSIWYGType::class], WysiwygThemeFontsExtension::getExtendedTypes());
    }

    public function testBuildsFontsPerThemeWithMainFontAsDefault(): void
    {
        $this->mockThemes([
            'acme-theme' => [
                'main' => ['family' => 'Montserrat'],
                'extra' => ['family' => 'Oswald'],
            ],
            'default' => [
                'main' => ['family' => 'Plus Jakarta Sans'],
            ],
        ]);

        $plugin = $this->resolvePlugin([
            ['name' => 'default', 'active' => false],
            ['name' => 'acme-theme', 'active' => true],
        ]);

        self::assertSame(WysiwygThemeFontsExtension::PLUGIN_JS_MODULE, $plugin['jsmodule']);
        self::assertSame('acme-theme', $plugin['activeTheme']);
        self::assertSame(
            [
                'default' => '"Montserrat", sans-serif',
                'options' => [
                    ['id' => '"Montserrat", sans-serif', 'label' => 'Montserrat'],
                    ['id' => '"Oswald", sans-serif', 'label' => 'Oswald'],
                ],
            ],
            $plugin['themeFonts']['acme-theme'],
        );
        self::assertSame('"Plus Jakarta Sans", sans-serif', $plugin['themeFonts']['default']['default']);
    }

    public function testThemeWithoutMainFontHasNoDefault(): void
    {
        $this->mockThemes(['custom' => ['extra' => ['family' => 'Oswald'], 'broken' => []]]);

        $plugin = $this->resolvePlugin([['name' => 'custom', 'active' => true]]);

        self::assertSame(
            ['default' => null, 'options' => [['id' => '"Oswald", sans-serif', 'label' => 'Oswald']]],
            $plugin['themeFonts']['custom'],
        );
    }

    public function testThemeWithoutFontsGetsEmptyList(): void
    {
        $this->mockThemes(['bare' => []]);

        $plugin = $this->resolvePlugin([['name' => 'bare', 'active' => true]]);

        self::assertSame(['default' => null, 'options' => []], $plugin['themeFonts']['bare']);
    }

    public function testUnknownThemeIsSkipped(): void
    {
        $this->mockThemes([]);

        $plugin = $this->resolvePlugin([['name' => 'removed-theme', 'active' => true], ['active' => false]]);

        self::assertSame([], $plugin['themeFonts']);
        self::assertSame('removed-theme', $plugin['activeTheme']);
    }

    public function testNoThemesMeansNoActiveTheme(): void
    {
        $this->themeManager->expects(self::never())->method('getTheme');

        $plugin = $this->resolvePlugin([]);

        self::assertNull($plugin['activeTheme']);
        self::assertSame([], $plugin['themeFonts']);
    }

    public function testKeepsOtherBuilderPlugins(): void
    {
        $this->mockThemes([]);

        $resolver = $this->createResolver([]);
        $resolved = $resolver->resolve(['builder_plugins' => ['content-templates' => ['jsmodule' => 'x']]]);

        self::assertSame(['jsmodule' => 'x'], $resolved['builder_plugins']['content-templates']);
        self::assertArrayHasKey(WysiwygThemeFontsExtension::PLUGIN_NAME, $resolved['builder_plugins']);
    }

    private function mockThemes(array $fontsByTheme): void
    {
        $this->themeManager->method('hasTheme')
            ->willReturnCallback(static fn (string $name): bool => \array_key_exists($name, $fontsByTheme));
        $this->themeManager->method('getTheme')
            ->willReturnCallback(static fn (string $name): Theme => (new Theme($name))->setFonts($fontsByTheme[$name]));
    }

    private function resolvePlugin(array $themes): array
    {
        return $this->createResolver($themes)->resolve()['builder_plugins'][WysiwygThemeFontsExtension::PLUGIN_NAME];
    }

    private function createResolver(array $themes): OptionsResolver
    {
        $resolver = new OptionsResolver();
        $resolver->setDefaults([
            'builder_plugins' => [],
            'page-component' => ['options' => ['themes' => $themes]],
        ]);
        $this->extension->configureOptions($resolver);

        return $resolver;
    }
}
