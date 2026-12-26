"""Resumo mensal para o lojista: o que o clube devolveu, sem inventar causa.

É o e-mail que faz o lojista lembrar por que paga a mensalidade. Por isso ele
mostra números que já existem em `club_results` e nada além: nenhuma frase do
tipo "o clube trouxe X em vendas", porque não há grupo de controle para afirmar
isso. O texto fala o que é verificável: quem participa do clube comprou tanto,
tanto de crédito foi concedido e tanto foi usado.

Uma vez por mês por loja, e nunca para loja sem movimento no período.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from apps.core.delivery_tracking import enqueue_email
from apps.core.models import EmailDispatch
from apps.tenants.models import Tenant, TenantMembership

from .models import CounterPilot
from .results import club_results

logger = logging.getLogger(__name__)

PERIOD_DAYS = 30
REPEAT_GUARD = timedelta(days=20)   # beat mensal pode disparar duas vezes no mesmo dia


def owners(tenant):
    """E-mails de quem responde pela loja, sem repetir."""
    order = {TenantMembership.Role.OWNER: 0, TenantMembership.Role.ADMIN: 1}
    rows = sorted(
        TenantMembership.objects.filter(
            tenant=tenant, role__in=tuple(order),
        ).select_related("user"),
        key=lambda row: (order[row.role], row.id),   # dono primeiro, não ordem alfabética
    )
    seen, out = set(), []
    for row in rows:
        email = (getattr(row.user, "email", "") or "").strip()
        if email and email.lower() not in seen:
            seen.add(email.lower())
            out.append(email)
    return out[:5]


def summary_copy(*, store, gift, data):
    """(assunto, título, texto). Só o que os números sustentam."""
    unit = "crédito" if gift else "pontos"
    money = lambda cents: ("R$ " + f"{cents / 100:,.2f}").replace(",", "~").replace(".", ",").replace("~", ".")
    purchases, buyers = data["purchases"], data["buyers"]
    lines = [
        f"Nos últimos 30 dias, {buyers} " + ("cliente do clube comprou" if buyers == 1 else "clientes do clube compraram")
        + f" {purchases} " + ("vez" if purchases == 1 else "vezes") + f", somando {money(data['revenue_cents'])}.",
        f"Você concedeu {money(data['discount_cents']) if gift else str(data['issued']) + ' ' + unit}"
        + f" e suas clientes usaram {money(data['pulled_revenue_cents'])} em compras com desconto."
        if gift else
        f"Você concedeu {data['issued']} {unit} e {data['used']} foram usados.",
        f"{data['came_back']} " + ("cliente voltou" if data["came_back"] == 1 else "clientes voltaram")
        + " a comprar no período.",
    ]
    # "open" vem do painel como pendente/disponível/reservado: o que interessa aqui
    # é o que a cliente já pode usar.
    openv = data["open"]
    usable = openv["available"] if isinstance(openv, dict) else openv
    if usable:
        lines.append(f"Ainda há {money(usable) if gift else str(usable) + ' ' + unit} de saldo em aberto"
                     " com as suas clientes.")
    subject = f"Seu clube em 30 dias | {store}"
    return subject, f"O clube de {store} em 30 dias", " ".join(lines)


def due_tenants(now=None):
    """Lojas com clube ativo que ainda não receberam o resumo deste mês."""
    now = now or timezone.now()
    recent = set(EmailDispatch.objects.filter(
        kind=EmailDispatch.Kind.SUMMARY, created_at__gte=now - REPEAT_GUARD,
    ).values_list("reference_id", flat=True))
    return [t for t in Tenant.objects.filter(
        pk__in=CounterPilot.objects.filter(active=True).values("tenant_id"),
        status=Tenant.Status.ACTIVE,
    ) if t.pk not in recent]


def send_monthly(tenant):
    """Enfileira o resumo de uma loja. Devolve o motivo quando não envia."""
    from .tasks import send_club_summary
    data = club_results(tenant, days=PERIOD_DAYS)
    if not data["purchases"]:
        return "sem_movimento"
    if not owners(tenant):
        return "sem_destinatario"
    enqueue_email(EmailDispatch.Kind.SUMMARY, tenant.pk, send_club_summary, str(tenant.pk))
    return "enfileirado"


def scan_all():
    out = {}
    for tenant in due_tenants():
        out[str(tenant.pk)] = send_monthly(tenant)
    logger.info("club_monthly_summary lojas=%s", len(out))
    return out
