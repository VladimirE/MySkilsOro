<?php

declare(strict_types=1);

namespace __NAMESPACE__\Provider;

use Oro\Bundle\ConfigBundle\Config\ConfigManager;

/**
 * Turns the back-office sidebar color picked in system configuration into the colors the sidebar is painted with.
 *
 * - When no color is set, or the stored value is not a six-digit hex color, there is no palette and the
 *   sidebar keeps the stock admin look. The value is printed into a style element, so nothing else passes.
 * - The text and icon color is white on a dark background and near-black on a light one, by relative luminance.
 */
class BackofficeSidebarColorProvider
{
    public const string CONFIG_KEY = '__ALIAS__.backoffice_sidebar_color';
    public const string COLOR_PATTERN = '/^#[0-9a-fA-F]{6}$/';

    private const string LIGHT_FOREGROUND = '#ffffff';
    private const string DARK_FOREGROUND = '#181d27';
    private const float LUMINANCE_THRESHOLD = 0.4;
    private const float HOVER_MIX = 0.15;

    public function __construct(private readonly ConfigManager $configManager)
    {
    }

    /**
     * @return array{background: string, foreground: string, hover: string}|null
     */
    public function getPalette(): ?array
    {
        $color = $this->configManager->get(self::CONFIG_KEY);
        if (!\is_string($color) || !preg_match(self::COLOR_PATTERN, $color)) {
            return null;
        }

        $background = strtolower($color);
        $foreground = $this->getLuminance($background) > self::LUMINANCE_THRESHOLD
            ? self::DARK_FOREGROUND
            : self::LIGHT_FOREGROUND;

        return [
            'background' => $background,
            'foreground' => $foreground,
            'hover' => $this->mix($background, $foreground, self::HOVER_MIX),
        ];
    }

    private function getLuminance(string $hex): float
    {
        [$red, $green, $blue] = array_map(
            static function (int $channel): float {
                $value = $channel / 255;

                return $value <= 0.03928 ? $value / 12.92 : (($value + 0.055) / 1.055) ** 2.4;
            },
            $this->toRgb($hex)
        );

        return 0.2126 * $red + 0.7152 * $green + 0.0722 * $blue;
    }

    private function mix(string $base, string $tint, float $weight): string
    {
        $baseRgb = $this->toRgb($base);
        $tintRgb = $this->toRgb($tint);
        $mixed = [];
        foreach ($baseRgb as $index => $channel) {
            $mixed[] = (int)round($channel + ($tintRgb[$index] - $channel) * $weight);
        }

        return vsprintf('#%02x%02x%02x', $mixed);
    }

    /**
     * @return int[]
     */
    private function toRgb(string $hex): array
    {
        return array_map('hexdec', str_split(substr($hex, 1), 2));
    }
}
