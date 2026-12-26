"""Mudança de assinatura de uma loja, em um lugar só.

O comando `set_store_plan` e o painel do operador chamam esta função. Enquanto
não existe adaptador de cobrança (Nuvemshop e Mercado Pago vêm na 5b), é por
aqui que um Pix conferido à mão vira período pago.

O que esta função NÃO faz: encostar em saldo de cliente. Mudar assinatura mexe
na permissão de conceder crédito NOVO e em nada mais. Ver `access.py`.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Plan, Subscription

logger = logging.getLogger(__name__)

EDITABLE = ("plan_code", "state", "provider", "trial_days", "paid_until", "note")


class BillingOperationError(Exception):
    """Motivo em português, para mostrar a quem pediu."""


def _period_end(value):
    try:
        parsed = timezone.datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise BillingOperationError("Use AAAA-MM-DD na data do período pago.") from exc
    return (timezone.make_aware(parsed, timezone.get_current_timezone())
            if timezone.is_naive(parsed) else parsed)


def planned_changes(tenant, *, plan_code=None, state=None, provider=None,
                    trial_days=None, paid_until=None, note=""):
    """O que mudaria, sem gravar nada. É o que o --confirm mostra antes de agir."""
    subscription = (Subscription.objects.filter(tenant=tenant)
                    .select_related("plan").first())
    if subscription is None and not plan_code:
        raise BillingOperationError("Loja ainda não tem assinatura: informe o plano.")
    plan = subscription.plan if subscription else None
    if plan_code:
        plan = Plan.objects.filter(code=plan_code, active=True).first()
        if plan is None:
            raise BillingOperationError("Plano não encontrado ou inativo.")

    now = timezone.now()
    fields = {"plan": plan, "note": (note or "")[:200]}
    if provider:
        if provider not in dict(Subscription.Provider.choices):
            raise BillingOperationError("Provedor desconhecido.")
        fields["provider"] = provider
    if state:
        if state not in dict(Subscription.State.choices):
            raise BillingOperationError("Estado desconhecido.")
        fields["state"] = state
        fields["canceled_at"] = now if state == Subscription.State.CANCELED else None
    if trial_days is not None:
        fields["trial_ends_at"] = now + timedelta(days=int(trial_days))
        fields.setdefault("state", Subscription.State.TRIALING)
    if paid_until:
        fields["current_period_end"] = _period_end(paid_until)
        fields.setdefault("state", Subscription.State.ACTIVE)
    return subscription, fields


@transaction.atomic
def set_subscription(tenant, actor, **changes):
    if actor is None or not (actor.is_active and actor.is_superuser):
        raise BillingOperationError("Quem aprova precisa ser superusuário ativo.")
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise BillingOperationError(f"Campo não editável: {', '.join(sorted(unknown))}.")
    subscription, fields = planned_changes(tenant, **changes)
    before = subscription.state if subscription else None
    if subscription is None:
        subscription = Subscription.objects.create(tenant=tenant, **fields)
    else:
        for key, value in fields.items():
            setattr(subscription, key, value)
        subscription.save()
    logger.warning("store_subscription tenant=%s from=%s to=%s plan=%s actor=%s",
                   tenant.pk, before, subscription.state, subscription.plan.code, actor.pk)
    return subscription
