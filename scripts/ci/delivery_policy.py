"""Política versionada de distribuição completa nas branches de release."""
# Develop publica binários, pré-release e GHCR após os gates completos.
DEVELOP_DESKTOP_ENABLED = True


def delivery_mode(branch):
    return 'ghcr_only' if branch == 'develop' and not DEVELOP_DESKTOP_ENABLED else 'full'


def validate_delivery(plan):
    mode = plan.get('delivery_mode', 'full')  # planos anteriores continuam completos
    if mode not in ('full', 'ghcr_only') or (mode == 'ghcr_only' and plan.get('branch') != 'develop'):
        raise ValueError('Entrega somente GHCR é permitida exclusivamente em develop.')
    return mode
