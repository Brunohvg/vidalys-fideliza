"""Indicação: a cliente traz uma amiga, as duas ganham.

É o laço de aquisição mais barato da categoria e o único mecanismo das
plataformas concorrentes que não tínhamos. Sem ele o clube só cresce na
velocidade do esforço manual do lojista.

Duas decisões que valem explicar:

1. O pagamento acontece na PRIMEIRA COMPRA da indicada, não no cadastro.
   Cadastro é grátis de fabricar; compra paga, não. É o que separa indicação
   de fraude e é por isso que o crédito nasce preso a uma venda real.

2. O código é por participante e por loja. Ele não revela nada sobre quem
   indicou - nem nome, nem e-mail, nem o id - porque circula em grupo de
   WhatsApp e acaba na mão de estranhos.
"""
import secrets
import uuid

from django.conf import settings
from django.db import models

# Sem vogais nem caracteres que se confundem lidos em voz alta ou no papel:
# nada de O/0, I/1, S/5. Quem dita o código para a amiga no caixa agradece.
ALPHABET = "23456789BCDFGHJKLMNPQRTVWXYZ"
CODE_LENGTH = 8


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


class ReferralProgram(models.Model):
    """Regra de indicação da loja. Uma por loja, desligada por padrão."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE,
                                  related_name="referral_program")
    active = models.BooleanField(default=False)
    referrer_points = models.PositiveIntegerField(default=200)
    friend_points = models.PositiveIntegerField(default=200)
    # A compra que fecha a indicação precisa valer alguma coisa, senão uma
    # venda de R$ 1 no balcão vira moeda de troca.
    minimum_purchase_cents = models.PositiveBigIntegerField(default=5000)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(referrer_points__lte=100000)
                & models.Q(friend_points__lte=100000),
                name="referral_points_within_reason",
            ),
        ]

    def __str__(self):
        return f"Indicação {self.tenant_id}"


class ReferralCode(models.Model):
    """Código de uma participante nesta loja. Criado quando ela pede o dela."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE,
                               related_name="referral_codes")
    participant = models.OneToOneField("participants.ProgramParticipant",
                                       on_delete=models.CASCADE, related_name="referral_code")
    code = models.CharField(max_length=16)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="referral_code_once_per_store"),
        ]
        indexes = [models.Index(fields=["tenant", "code"])]

    def __str__(self):
        return self.code


class Referral(models.Model):
    """Uma indicação: quem trouxe, quem veio, e se já foi paga.

    A indicada só pode ser indicada uma vez na vida da loja. É a trava que
    impede alguém de refazer a mesma indicação com códigos diferentes.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Aguardando a primeira compra"
        SETTLED = "settled", "Paga"
        BLOCKED = "blocked", "Não vale"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE,
                               related_name="referrals")
    referrer = models.ForeignKey("participants.ProgramParticipant", on_delete=models.CASCADE,
                                 related_name="referrals_made")
    friend = models.ForeignKey("participants.ProgramParticipant", on_delete=models.CASCADE,
                               related_name="referral_received")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    settling_sale = models.ForeignKey("sales.SaleRecord", null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name="+")
    # Quanto cada lado recebeu, congelado no pagamento: mudar a regra depois
    # não reescreve o que já foi pago.
    referrer_points = models.PositiveIntegerField(default=0)
    friend_points = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "friend"],
                                    name="referral_friend_only_once"),
            models.CheckConstraint(condition=~models.Q(referrer=models.F("friend")),
                                   name="referral_needs_two_people"),
        ]
        indexes = [models.Index(fields=["tenant", "referrer", "status"])]

    def __str__(self):
        return f"{self.referrer_id} -> {self.friend_id} ({self.status})"
