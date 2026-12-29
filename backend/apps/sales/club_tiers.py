"""Nível VIP do clube: resolve o nível a partir do gasto dos últimos 365 dias.

Só leitura e aritmética inteira. Não credita, não reserva e não escreve nada:
quem credita continua sendo o caminho da venda, que apenas pergunta aqui qual
multiplicador usar.
"""
from datetime import timedelta

from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import ClubTier, SaleRecord

WINDOW_DAYS = 365
BASE_BPS = 10_000


def rolling_spend_cents(tenant_id, participant_id, *, as_of=None):
    """Gasto do participante na janela. Venda recusada, cancelada ou estornada não conta."""
    as_of = as_of or timezone.now()
    since = as_of - timedelta(days=WINDOW_DAYS)
    from .campaign_engine import COUNTED
    total = (
        SaleRecord.objects.filter(tenant_id=tenant_id, participant_id=participant_id)
        .filter(COUNTED)
        .annotate(at=Coalesce("reported_paid_at", "created_at"))
        .filter(at__gte=since, at__lte=as_of)
        .aggregate(total=Sum("eligible_amount_cents"))["total"]
    )
    return int(total or 0)


def tier_for(tenant_id, participant_id, *, as_of=None):
    """Nível do participante agora, ou None quando a loja não configurou níveis.

    Devolve o nível mais alto cujo mínimo o gasto alcança. Um nível com mínimo
    zero funciona como faixa de entrada; sem ele, quem gasta pouco simplesmente
    não tem nível e pontua na taxa normal.
    """
    tiers = list(ClubTier.objects.filter(tenant_id=tenant_id))
    if not tiers:
        return None
    spent = rolling_spend_cents(tenant_id, participant_id, as_of=as_of)
    reached = [tier for tier in tiers if tier.minimum_spend_cents <= spent]
    return max(reached, key=lambda t: t.minimum_spend_cents) if reached else None


def multiplier_bps(tenant_id, participant_id, *, as_of=None):
    """Multiplicador a aplicar na pontuação. 10000 = 1x, sem efeito."""
    tier = tier_for(tenant_id, participant_id, as_of=as_of)
    return tier.multiplier_bps if tier else BASE_BPS


def ladder(tenant_id, participant_id=None):
    """Escada de níveis para a tela: faixas, e onde a cliente está, se informada."""
    tiers = list(ClubTier.objects.filter(tenant_id=tenant_id))
    if not tiers:
        return {"tiers": [], "current": None, "spent_cents": 0, "next": None}
    spent = rolling_spend_cents(tenant_id, participant_id) if participant_id else 0
    current = tier_for(tenant_id, participant_id) if participant_id else None
    upcoming = [t for t in tiers if t.minimum_spend_cents > spent]
    following = min(upcoming, key=lambda t: t.minimum_spend_cents) if upcoming else None
    return {
        "tiers": [
            {"id": str(t.id), "name": t.name,
             "minimum_spend_cents": t.minimum_spend_cents,
             "multiplier_bps": t.multiplier_bps}
            for t in tiers
        ],
        "current": str(current.id) if current else None,
        "spent_cents": spent,
        "next": (
            {"name": following.name,
             "missing_cents": following.minimum_spend_cents - spent}
            if following else None
        ),
    }


def membership_counts(tenant_id, *, as_of=None):
    """Quantas participantes ativas caem em cada nível, e quantas ficam fora.

    Criar um nível de R$ 5.000 sem saber que ninguém chega lá é decidir no
    escuro, então a tela de níveis precisa deste número. O custo é UMA
    agregação agrupada sobre as vendas da janela mais uma contagem de
    participantes: nada de uma consulta por cliente.

    Quem não tem venda na janela não aparece na agregação e entra com gasto
    zero, que é o valor certo para ela.
    """
    from apps.participants.models import ProgramParticipant
    from .campaign_engine import COUNTED

    tiers = list(ClubTier.objects.filter(tenant_id=tenant_id))
    active = ProgramParticipant.objects.filter(
        tenant_id=tenant_id, status=ProgramParticipant.Status.ACTIVE,
    )
    total = active.count()
    if not tiers:
        return {"by_tier": {}, "without_tier": total, "active": total}

    as_of = as_of or timezone.now()
    since = as_of - timedelta(days=WINDOW_DAYS)
    spent_by_participant = {
        row["participant_id"]: int(row["total"] or 0)
        for row in SaleRecord.objects
        .filter(tenant_id=tenant_id, participant_id__in=active.values("pk"))
        .filter(COUNTED)
        .annotate(at=Coalesce("reported_paid_at", "created_at"))
        .filter(at__gte=since, at__lte=as_of)
        .values("participant_id")
        .annotate(total=Sum("eligible_amount_cents"))
    }

    counts = {str(tier.id): 0 for tier in tiers}
    without = 0
    for participant_id in active.values_list("pk", flat=True):
        spent = spent_by_participant.get(participant_id, 0)
        reached = [tier for tier in tiers if tier.minimum_spend_cents <= spent]
        if reached:
            counts[str(max(reached, key=lambda t: t.minimum_spend_cents).id)] += 1
        else:
            without += 1
    return {"by_tier": counts, "without_tier": without, "active": total}
