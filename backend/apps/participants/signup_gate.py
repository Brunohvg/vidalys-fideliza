"""A loja decide quando abre a própria adesão, não um interruptor do servidor.

`FIDELIZA_PUBLIC_SIGNUP_ENABLED` era um só para todas as lojas e vinha desligado:
loja nova instalava o app e a página de adesão não abria para ninguém, sem nada
que o lojista pudesse fazer. Agora ele é só freio de emergência do provedor
(ligado por padrão) e quem manda é o estado de cada loja.

A regra de conteúdo é a mesma que o código já exigia (regulamento publicado com
aviso de privacidade de verdade); o que muda é que ela passa a ser por loja.
Ter o clube ativado NÃO entra aqui de propósito: a loja pode reunir gente antes
de ligar a pontuação, e `CounterPilot` nasce de uma visita à tela de ativação,
não de uma decisão do lojista.
"""
from django.conf import settings

from apps.tenants.models import Tenant

MIN_PRIVACY_NOTICE = 120


def _provider_brake_released() -> bool:
    return bool(getattr(settings, "FIDELIZA_PUBLIC_SIGNUP_ENABLED", True))


def terms_ready(terms) -> bool:
    """Regulamento publicado e com aviso de privacidade preenchido."""
    return bool(terms and terms.active
                and len(terms.privacy_notice.strip()) >= MIN_PRIVACY_NOTICE)


def _terms_for(tenant, terms):
    if terms is not None or tenant is None:
        return terms
    from .enrollment_models import ProgramTerms
    return ProgramTerms.objects.filter(tenant=tenant, active=True).first()


def public_signup_open(tenant, *, terms=None) -> bool:
    """A página de adesão desta loja aceita gente nova agora?"""
    if not _provider_brake_released():
        return False
    if tenant is None or tenant.status != Tenant.Status.ACTIVE:
        return False
    return terms_ready(_terms_for(tenant, terms))


def signup_blockers(tenant, *, terms=None) -> list[str]:
    """Por que a adesão ainda não abriu, em palavras que o lojista entende."""
    if not _provider_brake_released():
        return ["Adesão pública suspensa pelo provedor."]
    out = []
    if tenant is None or tenant.status != Tenant.Status.ACTIVE:
        out.append("A loja ainda não está ativa.")
    terms = _terms_for(tenant, terms)
    if not terms or not terms.active:
        out.append("Publique o regulamento do clube em Configurações.")
    elif len(terms.privacy_notice.strip()) < MIN_PRIVACY_NOTICE:
        out.append("Complete o aviso de privacidade do regulamento.")
    return out
