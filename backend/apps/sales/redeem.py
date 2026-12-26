"""Uma decisão só: a cliente pode trocar esta recompensa agora, e onde?

O portal da cliente não deduz nada: recebe, por recompensa, o estado e os canais que
abrem de verdade. As mesmas condições que o portal mostra são as que issue_coupon (site)
e reserve_reward (caixa) exigem, então nunca há botão para algo que o servidor recusa.

Estados (ordem de prioridade):
- "paused"     clube pausado ou fora de operação na loja
- "sold_out"   recompensa atingiu o limite de usos
- "waiting"    faltam pontos liberados, mas os pendentes cobrem: é só esperar a carência
- "missing"    faltam pontos (missing = quantos)
- "unavailable" pontos suficientes, mas nenhum canal aberto agora (ex.: cupons do site pausados)
- "ready"      pode trocar; site/counter dizem onde
"""
from .models import DiscountRewardDraft, OnlineCoupon


def channels_open(tenant):
    """Onde a troca de pontos abre hoje nesta loja (independe da cliente)."""
    from .online import coupons_live
    from .pilot import counter_enabled
    from .policy import can_operate
    operating = can_operate(tenant)
    return {
        "paused": not operating,
        "site": bool(operating and can_operate(tenant, "site_coupon") and coupons_live(tenant)),
        "counter": bool(operating and counter_enabled(tenant)),
    }


def _taken(reward):
    from .pilot import _used
    return _used(reward) + OnlineCoupon.objects.filter(reward=reward).exclude(
        state__in=(OnlineCoupon.State.CANCELLED, OnlineCoupon.State.EXPIRED, OnlineCoupon.State.FAILED)).count()


def reward_availability(tenant, *, available, pending):
    """{reward_id: {"state", "missing", "site", "counter"}} para as recompensas de pontos publicadas."""
    from .pilot import _rewards_qs
    open_now = channels_open(tenant)
    site_ids = set(_rewards_qs(tenant.pk, "nuvemshop").values_list("pk", flat=True))
    counter_ids = set(_rewards_qs(tenant.pk, "counter").values_list("pk", flat=True))
    rewards = DiscountRewardDraft.objects.filter(pk__in=site_ids | counter_ids)
    out = {}
    for reward in rewards:
        site = open_now["site"] and reward.pk in site_ids
        counter = open_now["counter"] and reward.pk in counter_ids
        missing = max(0, reward.points_cost - (available or 0))
        if open_now["paused"]:
            state = "paused"
        elif reward.max_redemptions is not None and _taken(reward) >= reward.max_redemptions:
            state = "sold_out"
        elif missing and (pending or 0) >= missing:
            state = "waiting"
        elif missing:
            state = "missing"
        elif not (site or counter):
            state = "unavailable"
        else:
            state = "ready"
        out[str(reward.pk)] = {"state": state, "missing": missing,
                               "site": state == "ready" and site, "counter": state == "ready" and counter}
    return out
