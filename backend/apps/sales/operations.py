"""Mudança de modo de operação de uma loja, em um lugar só.

O comando `set_store_operation` e o painel do operador chamam esta função. A
regra de quem pode e do que é exigido não pode existir em duas cópias: uma delas
envelheceria e a diferença só apareceria no dia em que uma loja subisse para
comercial sem cumprir os requisitos.

Quem aprova é sempre um superusuário ativo. Voltar para teste é sempre aceito e
reaplica os tetos baixos na hora, porque conter é urgente e liberar não é.
"""
import logging

from django.db import transaction
from django.utils import timezone

from .models import CounterPilot
from .policy import COMMERCIAL, TEST, blockers

logger = logging.getLogger(__name__)

MODES = (TEST, COMMERCIAL)


class OperationError(Exception):
    """Motivo em português, para mostrar a quem pediu."""


@transaction.atomic
def set_operation_mode(tenant, mode, actor):
    if mode not in MODES:
        raise OperationError("Modo inválido: use test ou commercial.")
    if actor is None or not (actor.is_active and actor.is_superuser):
        raise OperationError("Quem aprova precisa ser superusuário ativo.")
    pilot = CounterPilot.objects.select_for_update().filter(tenant=tenant).first()
    if pilot is None:
        raise OperationError("A loja ainda não configurou o clube (Meu clube → Ativar).")
    before = pilot.operation_mode
    if mode == COMMERCIAL:
        pilot.operation_mode, pilot.commercial_at, pilot.commercial_by = COMMERCIAL, timezone.now(), actor
        missing = blockers(pilot)
        if missing:
            raise OperationError("Faltam requisitos para o modo comercial:\n- " + "\n- ".join(missing))
    else:
        pilot.operation_mode, pilot.commercial_at, pilot.commercial_by = TEST, None, None
    pilot.save(update_fields=["operation_mode", "commercial_at", "commercial_by", "updated_at"])
    logger.warning("store_operation tenant=%s from=%s to=%s actor=%s", tenant.pk, before, mode, actor.pk)
    return {"mode": mode, "previous": before}
