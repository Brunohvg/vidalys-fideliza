"""Crédito do bônus de campanha.

Até aqui campanha só aparecia no Meu Clube: nenhum ponto saía. Este módulo
credita de verdade, reusando o mesmo ledger, o mesmo orçamento e a mesma
carência das vendas de balcão — campanha não é uma segunda carteira nem um
caminho que escapa do teto.

Três garantias que não podem cair:

1. O grupo de comparação NUNCA recebe. É o que faz o resultado significar
   alguma coisa; creditar nele destrói a única medida honesta que temos.
2. Idempotente por (campanha, participante): rodar duas vezes não paga duas
   vezes, porque a referência da origem é derivada dos dois ids.
3. O orçamento do piloto manda. Quando acaba, para e diz quantos ficaram de
   fora, em vez de estourar em silêncio.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.participants.models import ProgramParticipant
from apps.points.models import PointLot
from apps.points.services import create_pending_lot
from .campaign_engine import eligible_ids, params_of, phase, split, start_of
from .models import CounterPilot
from .pilot import _terms, issued_points
from .policy import effective_budget

CHANNEL = "campaign"


class CampaignCreditBlocked(ValueError):
    """Motivo pelo qual a campanha não pode pagar agora."""


def source_reference(campaign_id, participant_id):
    """Chave estável do crédito. Os dois ids inteiros cabem no padrão (70 chars)."""
    return f"camp:{campaign_id.hex}:{participant_id.hex}"


def already_paid(tenant_id, campaign_id):
    """Participantes que já receberam o bônus desta campanha."""
    prefix = f"camp:{campaign_id.hex}:"
    return set(
        PointLot.objects.filter(
            tenant_id=tenant_id, channel=CHANNEL, source_reference__startswith=prefix,
        ).values_list("wallet__participant_id", flat=True)
    )


def recipients(campaign):
    """Quem deve receber agora: público tratado, menos quem já recebeu.

    O grupo de comparação sai aqui e não volta em nenhum ponto adiante.

    O público é congelado no início da campanha, com o mesmo as_of que
    audience() e result() usam. Calcular com a data de hoje pagaria quem
    entrou no critério depois — gente que a medição de resultado não conta
    como tratada, o que faria a comparação mentir a favor da campanha.
    """
    params = params_of(campaign)
    month = campaign.starts_on.month if campaign.starts_on else None
    ids = eligible_ids(
        campaign.tenant_id, campaign.goal, window_days=campaign.window_days,
        inactive_days=campaign.inactive_days, near_points=campaign.near_points,
        month=month, as_of=start_of(campaign.starts_on),
    )
    treated, _control = split(campaign.id, ids, params["holdout_percent"], params["max_customers"])
    paid = already_paid(campaign.tenant_id, campaign.id)
    return [pid for pid in treated if pid not in paid]


@transaction.atomic
def grant_campaign_bonus(*, campaign, operator):
    """Credita o bônus a quem ainda não recebeu. Devolve o que aconteceu.

    Não envia mensagem: o aviso de saldo é outro caminho, com o consentimento
    de novidades. Aqui só entra ponto.
    """
    if phase(campaign) != "live":
        raise CampaignCreditBlocked("Só campanha no ar pode pagar bônus.")
    terms = _terms(campaign.tenant_id)
    if terms is None:
        raise CampaignCreditBlocked("Defina a regra de pontos antes de pagar bônus.")
    hold_days, validity_days, rule_version = terms
    pilot = CounterPilot.objects.select_for_update().filter(tenant_id=campaign.tenant_id).first()
    if pilot is None or not pilot.active:
        raise CampaignCreditBlocked("Ative o clube antes de pagar bônus de campanha.")
    # Bônus de campanha é crédito NOVO, e dos grandes: um clique paga a base
    # inteira. A regra da cobrança vale aqui como vale na venda - o ledger não
    # pergunta pela assinatura (de propósito, para resgate e estorno nunca
    # pararem), então este caminho precisa perguntar por conta própria.
    from apps.billing.access import blockers as billing_blockers
    atraso = billing_blockers(campaign.tenant_id)
    if atraso:
        raise CampaignCreditBlocked(atraso[0])

    left = effective_budget(pilot) - issued_points(campaign.tenant_id)
    if left <= 0:
        raise CampaignCreditBlocked("Orçamento de pontos esgotado.")

    wanted = recipients(campaign)
    people = {
        p.pk: p for p in ProgramParticipant.objects.select_for_update().filter(
            pk__in=wanted, tenant_id=campaign.tenant_id,
            status=ProgramParticipant.Status.ACTIVE,
        )
    }
    now = timezone.now()
    unlock_at = now + timedelta(days=hold_days)
    expires_at = unlock_at + timedelta(days=validity_days)
    bonus = campaign.bonus_points

    granted, points_total, skipped_budget = 0, 0, 0
    for pid in wanted:
        participant = people.get(pid)
        if participant is None:
            continue                      # saiu do clube entre a seleção e agora
        if left < bonus:
            skipped_budget += 1
            continue
        reference = source_reference(campaign.id, pid)
        create_pending_lot(
            participant=participant, channel=CHANNEL, source_reference=reference,
            eligible_amount_cents=0,      # bônus não tem compra por trás
            points=bonus, rule_version=rule_version,
            paid_at=now, unlock_at=unlock_at, expires_at=expires_at,
            verification_digest=_digest(campaign.id, pid, bonus, operator),
        )
        granted += 1
        points_total += bonus
        left -= bonus
    return {
        "granted": granted, "points": points_total,
        "skipped_budget": skipped_budget, "budget_left": max(left, 0),
    }


def _digest(campaign_id, participant_id, points, operator):
    import hashlib
    raw = f"{campaign_id}|{participant_id}|{points}|{getattr(operator, 'pk', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()
