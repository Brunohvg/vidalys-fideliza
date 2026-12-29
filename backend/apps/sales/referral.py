"""Indicação: registro do convite e pagamento na primeira compra.

O pagamento acontece na PRIMEIRA COMPRA da indicada, nunca no cadastro.
Cadastro é grátis de fabricar; compra paga, não. Toda a defesa contra fraude
sai dessa escolha, e as travas abaixo só a completam:

- a indicada é nova na loja: quem já comprava não pode ser "indicada";
- ninguém se indica, e ninguém é indicado duas vezes (constraint no banco);
- a compra que fecha precisa alcançar o mínimo da loja;
- a compra precisa ter gerado pontos de verdade - venda cancelada, estornada
  ou anterior à adesão não fecha indicação nenhuma;
- o crédito passa pelo mesmo orçamento e pela mesma carência do balcão. Não
  existe segunda carteira.
"""
import hashlib
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.participants.models import ProgramParticipant
from apps.points.models import PointLot
from apps.points.services import create_pending_lot
from .models import CounterPilot, Referral, ReferralCode, ReferralProgram, SaleRecord
from .pilot import _terms, issued_points
from .policy import effective_budget
from .referral_models import new_code

CHANNEL = "referral"
MAX_ATTEMPTS = 8


def program_of(tenant_id):
    """Regra da loja, ou None quando ela nunca mexeu nisso."""
    return ReferralProgram.objects.filter(tenant_id=tenant_id).first()


def code_for(participant):
    """Código da participante, criado na primeira vez que ela pede.

    Criar sob demanda evita gerar código para quem nunca vai indicar e mantém
    a tabela do tamanho de quem de fato usa.
    """
    existing = ReferralCode.objects.filter(participant=participant).first()
    if existing is not None:
        return existing
    for _ in range(MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return ReferralCode.objects.create(
                    tenant_id=participant.tenant_id, participant=participant, code=new_code())
        except IntegrityError:
            continue      # colisão de código na mesma loja: tenta outro
    raise RuntimeError("Não foi possível gerar um código de indicação.")


def referrer_for(tenant_id, code):
    """Quem indicou, a partir do código. None quando o código não existe."""
    if not isinstance(code, str) or not 4 <= len(code.strip()) <= 16:
        return None
    found = ReferralCode.objects.select_related("participant").filter(
        tenant_id=tenant_id, code=code.strip().upper()).first()
    if found is None or found.participant.status != ProgramParticipant.Status.ACTIVE:
        return None
    return found.participant


# Canais que nascem de um bônus, não de uma compra: um crédito de campanha ou a
# própria indicação não fazem de ninguém cliente da casa.
BONUS_CHANNELS = ("campaign", "referral")


def is_new_customer(tenant_id, participant):
    """Ela ainda não comprou nesta loja, por nenhum caminho.

    O balcão deixa SaleRecord; o site credita direto no ledger, sem SaleRecord
    nenhum. Olhar só as vendas de balcão fazia a loja pagar indicação por uma
    cliente que já comprava no site há meses - exatamente quem o programa não
    deveria pagar. Os dois sinais juntos cobrem os dois caminhos.
    """
    if SaleRecord.objects.filter(tenant_id=tenant_id, participant=participant).exists():
        return False
    return not (PointLot.objects
                .filter(tenant_id=tenant_id, wallet__participant=participant)
                .exclude(channel__in=BONUS_CHANNELS).exists())


def register(*, tenant_id, code, friend):
    """Guarda o convite. Não paga nada: o pagamento é na primeira compra.

    Devolve a indicação criada, ou None quando o convite não vale. Nunca
    levanta por convite inválido: um código errado digitado no cadastro não
    pode impedir a pessoa de entrar no clube.
    """
    program = program_of(tenant_id)
    if program is None or not program.active:
        return None
    referrer = referrer_for(tenant_id, code)
    if referrer is None or referrer.pk == friend.pk:
        return None
    # Quem já comprou aqui não é indicada: é cliente da casa.
    if not is_new_customer(tenant_id, friend):
        return None
    try:
        with transaction.atomic():
            return Referral.objects.create(tenant_id=tenant_id, referrer=referrer, friend=friend)
    except IntegrityError:
        return None       # já foi indicada antes; a primeira vale


def _digest(referral_id, credit_reference, points):
    raw = f"indicacao|{referral_id}|{credit_reference}|{points}"
    return hashlib.sha256(raw.encode()).hexdigest()


def source_reference(referral_id, side):
    """Chave estável do crédito. `side` é "quem-indicou" ou "quem-veio"."""
    return f"ind:{referral_id.hex}:{side}"


def settle(*, tenant_id, participant, eligible_amount_cents, credit_reference, sale=None):
    """Fecha a indicação que esta compra completa, se houver uma.

    Chamada DEPOIS do crédito da venda, de propósito, e recebendo a referência
    do lote que acabou de nascer: só fecha indicação uma compra que de fato
    virou ponto. O caminho do site credita sem SaleRecord, então a venda vem
    opcional e serve só para o registro.

    Nunca levanta. Uma indicação que não pôde ser paga não pode derrubar o
    crédito da venda, que é o que a cliente está esperando.
    """
    try:
        return _settle(tenant_id, participant, eligible_amount_cents, credit_reference, sale)
    except Exception:                                  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception(
            "indicacao nao liquidada: tenant=%s referencia=%s", tenant_id, credit_reference)
        return "error"


def _settle(tenant_id, participant, eligible_amount_cents, credit_reference, sale):
    if participant is None or participant.pk is None:
        return "no_participant"
    referral = Referral.objects.select_for_update().filter(
        tenant_id=tenant_id, friend_id=participant.pk, status=Referral.Status.PENDING,
    ).first()
    if referral is None:
        return "nothing"

    program = program_of(tenant_id)
    if program is None or not program.active:
        return "off"
    base = eligible_amount_cents or 0
    if base < program.minimum_purchase_cents:
        return "below_minimum"
    # A compra precisa ter virado ponto. Sem o lote, não houve crédito: venda
    # anterior à adesão, orçamento estourado ou regra zerada - e uma compra
    # que não pagou a cliente não pode pagar a indicação.
    if not PointLot.objects.filter(
            tenant_id=tenant_id, source_reference=credit_reference).exists():
        return "sale_not_credited"

    terms = _terms(tenant_id)
    if terms is None:
        return "no_rule"
    hold_days, validity_days, rule_version = terms
    pilot = CounterPilot.objects.select_for_update().filter(tenant_id=tenant_id).first()
    if pilot is None or not pilot.active:
        return "club_paused"

    people = {
        p.pk: p for p in ProgramParticipant.objects.filter(
            pk__in=[referral.referrer_id, referral.friend_id],
            tenant_id=tenant_id, status=ProgramParticipant.Status.ACTIVE)
    }
    referrer = people.get(referral.referrer_id)
    friend = people.get(referral.friend_id)
    if referrer is None or friend is None:
        referral.status = Referral.Status.BLOCKED
        referral.save(update_fields=["status"])
        return "left_club"

    left = effective_budget(pilot) - issued_points(tenant_id)
    total = program.referrer_points + program.friend_points
    # Paga os dois lados ou nenhum: metade de uma indicação é pior do que
    # esperar, porque uma das duas vê a amiga receber e ela não.
    if left < total:
        return "budget"

    now = timezone.now()
    unlock_at = now + timedelta(days=hold_days)
    expires_at = unlock_at + timedelta(days=validity_days)
    for person, points, side in (
        (referrer, program.referrer_points, "quem-indicou"),
        (friend, program.friend_points, "quem-veio"),
    ):
        if points <= 0:
            continue
        create_pending_lot(
            participant=person, channel=CHANNEL,
            source_reference=source_reference(referral.id, side),
            eligible_amount_cents=0,          # bônus de indicação não tem compra própria
            points=points, rule_version=rule_version,
            paid_at=now, unlock_at=unlock_at, expires_at=expires_at,
            verification_digest=_digest(referral.id, credit_reference, points),
        )
    referral.status = Referral.Status.SETTLED
    referral.settled_at = now
    referral.settling_sale = sale
    referral.referrer_points = program.referrer_points
    referral.friend_points = program.friend_points
    referral.save(update_fields=["status", "settled_at", "settling_sale",
                                 "referrer_points", "friend_points"])
    return "settled"


def summary_for(participant):
    """O que mostrar para a cliente no Meu Clube."""
    made = Referral.objects.filter(tenant_id=participant.tenant_id, referrer=participant)
    return {
        "invited": made.count(),
        "settled": made.filter(status=Referral.Status.SETTLED).count(),
        "points_earned": sum(made.filter(status=Referral.Status.SETTLED)
                             .values_list("referrer_points", flat=True)),
    }
