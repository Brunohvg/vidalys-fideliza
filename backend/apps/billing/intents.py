"""Casar a assinatura que nasceu no Mercado Pago com a loja que a pediu.

No fluxo em que o cartão é digitado no checkout do provedor, nós não criamos a
assinatura: o lojista abre o link do plano e contrata lá. Não há onde carimbar
um identificador nosso.

Então invertemos: registramos a intenção no clique, e quando o aviso chega
procuramos a intenção que corresponde. A regra que importa está em
`match_for`: casa com UMA intenção aberta ou com nenhuma. Nunca com a mais
provável. Marcar a loja errada como paga é pior que não marcar nenhuma — a
errada ganha crédito que não comprou, e a certa continua bloqueada tendo pago.
"""
import logging

from django.db import transaction
from django.utils import timezone

from .models import Plan, Subscription, SubscriptionIntent

logger = logging.getLogger(__name__)


def normalize(email):
    return str(email or "").strip().lower()


@transaction.atomic
def open_intent(tenant, plan, payer_email):
    """Registra o clique em assinar. Uma intenção aberta por loja e plano."""
    email = normalize(payer_email)
    if not email:
        raise ValueError("Sem e-mail de cobrança não dá para casar a assinatura depois.")
    SubscriptionIntent.objects.filter(
        tenant=tenant, plan=plan, status=SubscriptionIntent.Status.OPEN
    ).update(status=SubscriptionIntent.Status.EXPIRED)
    return SubscriptionIntent.objects.create(tenant=tenant, plan=plan, payer_email=email)


def _fresh():
    limite = timezone.now() - timezone.timedelta(days=SubscriptionIntent.LIFETIME_DAYS)
    return SubscriptionIntent.objects.filter(
        status=SubscriptionIntent.Status.OPEN, created_at__gte=limite)


def match_for(*, payer_email, mercadopago_plan_id):
    """A intenção correspondente, ou None.

    None tem dois motivos, e os dois são "não sei": nenhuma intenção bate, ou
    mais de uma loja diferente bate. No segundo caso, escolher seria chutar.
    """
    email = normalize(payer_email)
    if not email or not mercadopago_plan_id:
        return None
    plan = Plan.objects.filter(mercadopago_plan_id=mercadopago_plan_id).first()
    if plan is None:
        return None
    candidatas = list(_fresh().filter(payer_email=email, plan=plan)
                      .select_related("tenant", "plan")[:5])
    if not candidatas:
        return None
    lojas = {c.tenant_id for c in candidatas}
    if len(lojas) > 1:
        logger.warning("intent_ambigua email_plano lojas=%s", len(lojas))
        return None
    return candidatas[0]


@transaction.atomic
def bind(intent, preapproval_id):
    """Liga a assinatura do provedor à loja, e fecha a intenção."""
    subscription = (Subscription.objects.select_for_update()
                    .filter(tenant=intent.tenant).first())
    if subscription is None:
        return None
    subscription.provider = Subscription.Provider.MERCADOPAGO
    subscription.plan = intent.plan
    subscription.external_reference = str(preapproval_id)
    subscription.save(update_fields=["provider", "plan", "external_reference"])

    intent.status = SubscriptionIntent.Status.MATCHED
    intent.matched_at = timezone.now()
    intent.preapproval_id = str(preapproval_id)
    intent.save(update_fields=["status", "matched_at", "preapproval_id"])
    logger.warning("intent_casada loja=%s plano=%s", intent.tenant_id, intent.plan.code)
    return subscription


def unmatched(limit=50):
    """Assinaturas que chegaram e não acharam dono. Vão para a retaguarda."""
    from .models import BillingEvent
    pendentes = (BillingEvent.objects
                 .filter(provider=Subscription.Provider.MERCADOPAGO,
                         subscription__isnull=True, processed_at__isnull=False)
                 .order_by("-created_at")[:limit])
    return [{"external_id": e.external_id, "kind": e.kind,
             "at": e.created_at.isoformat()} for e in pendentes]
