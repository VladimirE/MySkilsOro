<?php

declare(strict_types=1);

namespace __NAMESPACE__\Twig;

use __NAMESPACE__\Provider\BackofficeSidebarColorProvider;
use Psr\Container\ContainerInterface;
use Symfony\Contracts\Service\ServiceSubscriberInterface;
use Twig\Extension\AbstractExtension;
use Twig\TwigFunction;

/**
 * Exposes the back-office sidebar palette to the template that paints the sidebar.
 *
 * {@link BackofficeSidebarColorProvider} decides the colors; the provider is fetched lazily so pages that never
 * render the sidebar do not build it.
 */
class BackofficeSidebarColorExtension extends AbstractExtension implements ServiceSubscriberInterface
{
    public function __construct(private readonly ContainerInterface $container)
    {
    }

    #[\Override]
    public function getFunctions(): array
    {
        return [
            new TwigFunction('__PREFIX___backoffice_sidebar_palette', [$this, 'getPalette']),
        ];
    }

    /**
     * @return array{background: string, foreground: string, hover: string}|null
     */
    public function getPalette(): ?array
    {
        return $this->container->get(BackofficeSidebarColorProvider::class)->getPalette();
    }

    #[\Override]
    public static function getSubscribedServices(): array
    {
        return [BackofficeSidebarColorProvider::class];
    }
}
