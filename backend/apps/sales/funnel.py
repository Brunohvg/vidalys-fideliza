"""O número que o painel não mostra: pedido que chegou e não virou crédito.

A tela do clube hoje mostra quatro ✓ verdes de integração e uma barra de
orçamento quase vazia, sem ligar as duas coisas. Dá para o lojista olhar
"Pedidos do site chegando sozinhos ✓" e concluir que está funcionando — e estar
funcionando, e não estar produzindo nada.

Foi o que apareceu na homologação: 207 avisos de pedido recebidos, 116 vendas
registradas, TODAS em `awaiting_member`, e 301 pontos emitidos no total. O
encanamento está certo. O funil está vazio: quem comprou não é do clube.

Este módulo responde uma pergunta só, em uma frase: dos pedidos que chegaram,
quantos viraram crédito, e quando não viraram, por quê. Sem isso o lojista
otimiza a configuração, que já está certa, em vez da adesão, que é o problema.
"""
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from apps.nuvemshop.order_webhook_models import OrderWebhookEvent
from apps.participants.models import ProgramParticipant
from apps.points.models import PointLot

from .models import SaleRecord

PERIOD_DAYS = 30

# Por que uma venda do site não virou crédito. A ordem importa: é a ordem em que
# a tela deve sugerir o que fazer.
REASONS = {
    SaleRecord.State.AWAITING_MEMBER: (
        "quem comprou ainda não é do clube",
        "Convide no site e no e-mail de pós-venda: crédito antigo entra sozinho quando a pessoa adere.",
    ),
    SaleRecord.State.AWAITING_REVIEW: (
        "esperando conferência",
        "Confira em Vendas para o crédito sair.",
    ),
    SaleRecord.State.REJECTED: (
        "venda rejeitada na conferência",
        "Nada a fazer: a rejeição foi uma decisão da loja.",
    ),
}


def site_funnel(tenant, *, days=PERIOD_DAYS):
    """Pedidos que chegaram x pedidos que viraram crédito, com o motivo da diferença.

    Atenção ao desenho real do código, que não é o óbvio: pedido do site que DÁ
    crédito não cria `SaleRecord` nenhum — ele cria lote direto em `points`. O
    `SaleRecord` em `awaiting_member` é só o pedido ESTACIONADO, de quem comprou
    sem ser do clube. Então creditado conta lote, e perdido conta registro.
    Contar os dois na mesma tabela daria sempre zero creditado.

    Aviso repetido não conta duas vezes: a Nuvemshop pode mandar o mesmo pedido
    várias vezes, então os avisos são contados por pedido distinto.
    """
    since = timezone.now() - timedelta(days=days)
    events = (OrderWebhookEvent.objects
              .filter(tenant=tenant, received_at__gte=since)
              .exclude(topic=OrderWebhookEvent.Topic.BACKFILL)
              .values("order_id").distinct().count())

    parked = (SaleRecord.objects
              .filter(tenant=tenant, channel=SaleRecord.Channel.NUVEMSHOP,
                      created_at__gte=since, removed_at__isnull=True)
              .values("state").annotate(n=Count("pk")))
    by_state = {row["state"]: row["n"] for row in parked}

    credited = (PointLot.objects
                .filter(tenant=tenant, channel=SaleRecord.Channel.NUVEMSHOP,
                        created_at__gte=since, points_issued__gt=0)
                .values("source_reference").distinct().count())
    missed = sum(by_state.values())
    total = credited + missed

    blocked = [
        {"state": state, "count": by_state[state], "reason": REASONS[state][0],
         "what_to_do": REASONS[state][1]}
        for state in (SaleRecord.State.AWAITING_MEMBER, SaleRecord.State.AWAITING_REVIEW,
                      SaleRecord.State.REJECTED)
        if by_state.get(state)
    ]

    return {
        "days": days,
        "orders_arrived": events,
        "sales_recorded": total,
        "credited": credited,
        "missed": missed,
        "members_active": ProgramParticipant.objects.filter(
            tenant=tenant, status=ProgramParticipant.Status.ACTIVE).count(),
        "blocked": blocked,
        "headline": headline(events, total, credited, missed, blocked),
    }


def headline(arrived, recorded, credited, missed, blocked):
    """Uma frase. O lojista lê isto antes de qualquer configuração.

    Sem pedido no período a frase não inventa diagnóstico: diz que não há dado.
    """
    if not arrived and not recorded:
        return "Nenhum pedido chegou neste período."
    if missed and blocked:
        top = blocked[0]
        return (f"{recorded} pedido(s) chegaram e {missed} não geraram crédito: "
                f"{top['reason']}.")
    if credited and not missed:
        return f"{credited} pedido(s) chegaram e todos geraram crédito."
    return f"{recorded} pedido(s) registrados no período."
