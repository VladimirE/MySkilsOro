<?php

declare(strict_types=1);

namespace __NAMESPACE__\Tests\Unit\Provider;

use __NAMESPACE__\Provider\BackofficeSidebarColorProvider;
use Oro\Bundle\ConfigBundle\Config\ConfigManager;
use PHPUnit\Framework\TestCase;

class BackofficeSidebarColorProviderTest extends TestCase
{
    public function testADarkColorGetsAWhiteForeground(): void
    {
        self::assertSame(
            ['background' => '#1f5c99', 'foreground' => '#ffffff', 'hover' => '#4174a8'],
            $this->createProvider('#1F5C99')->getPalette()
        );
    }

    public function testALightColorGetsADarkForeground(): void
    {
        $palette = $this->createProvider('#ffe800')->getPalette();

        self::assertSame('#ffe800', $palette['background']);
        self::assertSame('#181d27', $palette['foreground']);
        self::assertSame('#dcca06', $palette['hover']);
    }

    /**
     * @dataProvider noPaletteProvider
     */
    public function testNoPaletteUnlessTheValueIsASixDigitHexColor(mixed $value): void
    {
        self::assertNull($this->createProvider($value)->getPalette());
    }

    public static function noPaletteProvider(): array
    {
        return [
            'not set' => [null],
            'empty' => [''],
            'short hex' => ['#fff'],
            'named color' => ['red'],
            'css injection' => ['#000000;}body{display:none'],
            'markup' => ['</style><script>'],
            'not a string' => [123456],
        ];
    }

    private function createProvider(mixed $value): BackofficeSidebarColorProvider
    {
        $configManager = $this->createMock(ConfigManager::class);
        $configManager->expects(self::once())
            ->method('get')
            ->with(BackofficeSidebarColorProvider::CONFIG_KEY)
            ->willReturn($value);

        return new BackofficeSidebarColorProvider($configManager);
    }
}
