"""O que a assinatura bloqueia, e sobretudo o que ela NUNCA bloqueia.

Atraso do lojista é problema do lojista. A cliente dele não pode perder o que
ganhou, nem ficar sem conseguir usar. Então:

NUNCA bloqueado, em nenhum estado:
  - resgate, incluindo a reserva que é o primeiro passo dele;
  - liberação da carência do que já foi ganho;
  - estorno, devolução e vencimento (baixas do ledger);
  - extrato e portal da cliente;
  - aviso de saldo liberado ou a vencer.

Bloqueado quando a loja está em atraso ou cancelada:
  - crédito NOVO: ganho no site e ganho no balcão. Só isso.

Onde esta regra entra: `apps.sales.pilot.can_grant`, e só ali. Ela NÃO entra em
`can_operate` nem em `pilot_enabled`, porque esses dois também decidem o portal
da cliente, os avisos de saldo e a liberação da carência — nada disso pode parar
porque o lojista atrasou. Crédito já concedido segue o seu curso até o fim.
"""
from datetime import timedelta

from django.utils import timezone

from .models import Subscription

GRACE_MESSAGE = "Assinatura em atraso: o clube não concede crédito novo até a regularização."
CANCELED_MESSAGE = "Assinatura cancelada: o clube não concede crédito novo."
NO_PLAN_MESSAGE = "Loja sem plano de assinatura."


def _subscription(tenant):
    tenant_id = getattr(tenant, "pk", tenant)
    return Subscription.objects.filter(tenant_id=tenant_id).select_related("plan").first()


def effective_state(subscription, now=None):
    """Estado de verdade, já contando teste vencido e período pago vencido.

    O campo `state` guarda o que o provedor disse por último; o tempo pode ter
    passado desde então, e ninguém garante que um webhook chegou.
    """
    if subscription is None:
        return None
    now = now or timezone.now()
    state = subscription.state
    if state == Subscription.State.CANCELED:
        return state
    if state == Subscription.State.TRIALING:
        if subscription.trial_ends_at and subscription.trial_ends_at <= now:
            return Subscription.State.PAST_DUE     # teste acabou e ninguém pagou
        return state
    if state == Subscription.State.ACTIVE and subscription.current_period_end:
        limit = subscription.current_period_end + timedelta(days=subscription.grace_days)
        if limit <= now:
            return Subscription.State.PAST_DUE
    return state


OPEN_STATES = (Subscription.State.TRIALING, Subscription.State.ACTIVE)


def grants_allowed(tenant, *, now=None):
    """A loja pode conceder crédito novo agora?

    Loja sem assinatura continua podendo: o controle de exposição de quem ainda
    não assinou é a política de operação (modo TESTE, com teto baixo), não a
    cobrança. Bloquear aqui deixaria toda loja antiga parada de uma vez.
    """
    subscription = _subscription(tenant)
    if subscription is None:
        return True
    return effective_state(subscription, now) in OPEN_STATES


def blockers(tenant, *, now=None):
    """Por que o crédito novo está parado, em palavras que o lojista entende."""
    subscription = _subscription(tenant)
    if subscription is None:
        return []
    state = effective_state(subscription, now)
    if state == Subscription.State.CANCELED:
        return [CANCELED_MESSAGE]
    if state == Subscription.State.PAST_DUE:
        return [GRACE_MESSAGE]
    return []


def snapshot(tenant, *, now=None):
    """Para o painel e para o painel do operador."""
    subscription = _subscription(tenant)
    if subscription is None:
        return {"plan": None, "state": None, "grants_allowed": True, "blockers": []}
    now = now or timezone.now()
    state = effective_state(subscription, now)
    return {
        "plan": {"code": subscription.plan.code, "name": subscription.plan.name,
                 "price_cents": subscription.plan.price_cents,
                 "max_participants": subscription.plan.max_participants},
        "provider": subscription.provider,
        "state": state,
        "state_label": Subscription.State(state).label,
        "trial_ends_at": subscription.trial_ends_at.isoformat() if subscription.trial_ends_at else None,
        "period_end": (subscription.current_period_end.isoformat()
                       if subscription.current_period_end else None),
        "grants_allowed": state in OPEN_STATES,
        "blockers": blockers(tenant, now=now),
    }


def over_plan_limit(tenant):
    """Participantes ativos acima do teto do plano. Não bloqueia nada: é aviso.

    Cortar o clube de quem cresceu seria punir justamente o lojista que está
    tendo resultado. Quem resolve isso é uma conversa de upgrade, não o código.
    """
    from apps.participants.models import ProgramParticipant
    subscription = _subscription(tenant)
    if subscription is None or subscription.plan.max_participants is None:
        return None
    active = ProgramParticipant.objects.filter(
        tenant_id=getattr(tenant, "pk", tenant),
        status=ProgramParticipant.Status.ACTIVE).count()
    extra = active - subscription.plan.max_participants
    return {"active": active, "limit": subscription.plan.max_participants,
            "over": extra} if extra > 0 else None
