"""Registrar a expiração dos pontos no ledger, em vez de deixá-los sumir.

O saldo da cliente sempre ignorou lotes vencidos, então o número na tela já
estava certo. O que faltava era a linha: no dia da validade ela via 571 pontos
e no dia seguinte 371, sem nada no extrato explicando para onde foram. O
relatório do lojista, que soma os eventos de expiração, marcava zero expirado
para sempre - porque ninguém nunca os escrevia.

Reservado fica de fora de propósito. Esses pontos estão presos num cupom que a
cliente tem na mão ou num vale aberto no balcão; quem fecha isso é o ciclo do
cupom (uso, cancelamento ou vencimento dele). Quando esse ciclo devolve os
pontos ao disponível, esta rotina os encontra na passagem seguinte e aí sim
escreve a linha.
"""
from django.db import transaction
from django.db.models import Case, IntegerField, Sum, When
from django.utils import timezone

from .models import PointEvent, PointLot
from .services import lot_balances, transition_points

# Quantos lotes uma passagem resolve. Vencer é operação de rotina, não de pico:
# o que sobrar fica para a hora seguinte, e nada se perde no caminho.
BATCH = 500


def _due(now):
    """Lotes vencidos que ainda têm pendente ou disponível para baixar.

    A conta é o saldo em si, somando os lançamentos desses dois baldes, e não a
    presença de um evento de expiração anterior. A diferença importa: um lote
    pode ter vencido com saldo só no pendente, ser baixado, e meses depois
    receber de volta no disponível os pontos que estavam presos num cupom
    cancelado. Filtrar por "já expirou uma vez" deixaria esses para trás; somar
    o saldo os encontra. E quando não sobra nada, a soma dá zero e o lote sai
    da fila sozinho, sem precisar de marca nenhuma.
    """
    return (PointLot.objects
            .filter(expires_at__lte=now)
            .annotate(sobra=Sum(Case(
                When(events__entries__bucket__in=("pending", "available"),
                     then="events__entries__delta"),
                default=0, output_field=IntegerField())))
            .filter(sobra__gt=0)
            .order_by("expires_at")[:BATCH])


def expire_due(now=None):
    """Escreve a expiração dos lotes vencidos. Idempotente; devolve o que baixou."""
    now = now or timezone.now()
    pontos, lotes = 0, 0
    for lot_id in list(_due(now).values_list("pk", flat=True)):
        baixou = 0
        try:
            with transaction.atomic():
                lot = PointLot.objects.select_for_update().get(pk=lot_id)
                if lot.expires_at > now:                      # mudou entre a leitura e o lock
                    continue
                saldo = lot_balances(lot)
                for bucket, kind in (("pending", PointEvent.Kind.EXPIRE_PENDING),
                                     ("available", PointEvent.Kind.EXPIRE_AVAILABLE)):
                    if saldo[bucket] > 0:
                        transition_points(lot_id=lot.pk, kind=kind, amount=saldo[bucket],
                                          idempotency_key=f"expire-{bucket}:{lot.pk}")
                        baixou += saldo[bucket]
        except (ValueError, PermissionError):
            # Loja desligada, participante removido, chave já usada com outro valor:
            # nenhum deles é motivo para parar a fila inteira.
            continue
        if baixou:
            pontos, lotes = pontos + baixou, lotes + 1
    return {"lotes": lotes, "pontos": pontos}
