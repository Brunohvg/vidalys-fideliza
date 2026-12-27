"""O que até agora só existia no /admin do Django, como fila de trabalho.

A diferença não é cosmética. O Admin lista tabelas; esta camada devolve as
quatro coisas que exigem ação de alguém, cada uma já dizendo há quanto tempo
está parada:

* pedido de privacidade aguardando tratamento;
* conta confirmada sem nenhuma empresa vinculada (cadastro que parou no meio);
* instalação Nuvemshop cujo vínculo diverge do tenant;
* cadastro de lojista esperando confirmação ou bloqueado.

Sobre idade: o modelo não guarda prazo nenhum, e eu não inventei um. Os dias
abaixo são limiar operacional nosso para ordenar a fila, não afirmação sobre
prazo legal. Se um dia o prazo da LGPD virar regra no produto, ele entra no
modelo, com nome, e não escondido num número aqui.
"""
from django.utils import timezone

from apps.core.models import EmailDispatch, MerchantEmailIdentity, MerchantRegistration
from apps.core.registration_operations import available, mask, state_label
from apps.nuvemshop.models import NuvemshopInstallation
from apps.nuvemshop.privacy_models import PrivacyWebhookRequest

# Parado mais que isto sobe para o topo da fila. Limiar nosso, não prazo legal.
PRIVACY_OLD_DAYS = 7
ORPHAN_OLD_DAYS = 2


def _days(moment):
    if not moment:
        return None
    return max(0, (timezone.now() - moment).days)


def privacy_queue(limit=50):
    """Pedidos de privacidade que ainda não foram tratados."""
    pendentes = (PrivacyWebhookRequest.objects
                 .filter(state__in=[PrivacyWebhookRequest.State.PENDING,
                                    PrivacyWebhookRequest.State.NEEDS_REVIEW])
                 .select_related("tenant").order_by("received_at")[:limit])
    linhas = []
    for pedido in pendentes:
        idade = _days(pedido.received_at)
        linhas.append({
            "id": str(pedido.id),
            "topic": pedido.topic,
            "topic_label": pedido.get_topic_display(),
            "state": pedido.state,
            "state_label": pedido.get_state_display(),
            "store_id": pedido.store_id,
            "store_name": pedido.tenant.name if pedido.tenant else None,
            "days_waiting": idade,
            "level": "alto" if (idade or 0) >= PRIVACY_OLD_DAYS else "medio",
        })
    return linhas


def orphan_accounts(limit=50):
    """Conta confirmada que não chegou a ter empresa. Cadastro parado no meio."""
    identidades = (MerchantEmailIdentity.objects.select_related("user")
                   .prefetch_related("user__tenant_memberships")
                   .order_by("-verified_at")[:200])
    linhas = []
    for identidade in identidades:
        if identidade.user.tenant_memberships.all():
            continue
        idade = _days(identidade.verified_at)
        linhas.append({
            "email": mask(identidade.normalized_email),
            "verified_at": identidade.verified_at.isoformat() if identidade.verified_at else None,
            "days_waiting": idade,
            "active": identidade.user.is_active,
            "level": "alto" if (idade or 0) >= ORPHAN_OLD_DAYS else "medio",
        })
        if len(linhas) >= limit:
            break
    return linhas


def installation_divergences():
    """Instalação cujo store_id não bate com o tenant. Nunca corrigir sozinho."""
    linhas = []
    for instalacao in (NuvemshopInstallation.objects
                       .select_related("tenant").order_by("-updated_at")[:200]):
        tenant = instalacao.tenant
        consistente = (tenant.platform == "nuvemshop"
                       and tenant.external_store_id == instalacao.store_id)
        if consistente:
            continue
        linhas.append({
            "store_slug": tenant.slug,
            "store_name": tenant.name,
            "platform": tenant.platform,
            "installation_store_id": instalacao.store_id,
            "tenant_store_id": tenant.external_store_id or None,
            "updated_at": instalacao.updated_at.isoformat(),
            "level": "alto",
        })
    return linhas


def registrations(limit=60, pending_only=True):
    """Cadastros de lojista, com as ações que cabem em cada situação."""
    consulta = MerchantRegistration.objects.order_by("-requested_at")
    linhas = []
    for cadastro in consulta[:300]:
        rotulo = state_label(cadastro)
        resolvido = rotulo == "Confirmado — empresa vinculada"
        if pending_only and resolvido:
            continue
        linhas.append({
            "id": str(cadastro.pk),
            "store_name": cadastro.store_name,
            "email": mask(cadastro.normalized_email),
            "state_label": rotulo,
            "requested_at": cadastro.requested_at.isoformat(),
            "days_waiting": _days(cadastro.requested_at),
            "actions": available(cadastro),
            "level": "alto" if "bloquead" in rotulo.lower() else "medio",
        })
        if len(linhas) >= limit:
            break
    return linhas


def email_health(hours=24):
    """Saúde do envio de e-mail. Resumo, não linha a linha."""
    desde = timezone.now() - timezone.timedelta(hours=hours)
    recentes = EmailDispatch.objects.filter(created_at__gte=desde)
    total = recentes.count()
    falhas = recentes.exclude(failure_type="").count() if total else 0
    return {"window_hours": hours, "total": total, "failed": falhas}


def backoffice():
    privacidade = privacy_queue()
    orfas = orphan_accounts()
    divergencias = installation_divergences()
    cadastros = registrations()
    return {
        "privacy": privacidade,
        "orphans": orfas,
        "divergences": divergencias,
        "registrations": cadastros,
        "email": email_health(),
        "totals": {
            "privacy": len(privacidade),
            "orphans": len(orfas),
            "divergences": len(divergencias),
            "registrations": len(cadastros),
            "high": sum(1 for grupo in (privacidade, orfas, divergencias, cadastros)
                        for linha in grupo if linha["level"] == "alto"),
        },
    }
