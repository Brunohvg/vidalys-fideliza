"""Assinatura da loja no Fideliza.

Uma regra manda em tudo aqui: **loja inadimplente nunca apaga saldo de cliente**.
O saldo é dívida do lojista com a cliente dele; se a gente apagasse, o problema
de cobrança viraria problema da cliente, e a loja e a Vidalys responderiam
juntas. Então atraso bloqueia **crédito novo** e para por aí: resgate, estorno,
vencimento, extrato e o portal da cliente continuam de pé. Quem garante isso é
o ledger, que já separa baixa de concessão (`SETTLEMENT_KINDS`).

Cobrança em si fica com o provedor:
- `nuvemshop`: na fatura que o lojista já paga à plataforma (melhor conversão,
  some com churn de cartão vencido);
- `mercadopago`: assinatura por `preapproval`, para loja fora da Nuvemshop;
- `manual`: Pix ou boleto conferido à mão, que é como os primeiros clientes entram.
"""
import uuid

from django.db import models


class Plan(models.Model):
    """Faixa de preço por participantes ativos."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    price_cents = models.PositiveIntegerField()
    max_participants = models.PositiveIntegerField(
        null=True, blank=True, help_text="Vazio = sem teto de participantes.")
    active = models.BooleanField(default=True)
    # Id do plano no Mercado Pago. Vazio = ainda não publicado lá, e nesse caso
    # a loja só assina por Pix conferido à mão.
    mercadopago_plan_id = models.CharField(max_length=60, blank=True, default="")
    # Preço com que este plano foi publicado lá. Diferente de `price_cents`
    # significa que o Mercado Pago ainda cobra o antigo: discordância sobre
    # dinheiro tem que ficar visível, nunca implícita.
    mercadopago_price_cents = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("price_cents",)
        verbose_name = "Plano"
        verbose_name_plural = "Planos"

    def __str__(self):
        return f"{self.name} ({self.code})"


class Subscription(models.Model):
    """Situação de pagamento de uma loja. Uma por loja."""

    class Provider(models.TextChoices):
        NUVEMSHOP = "nuvemshop", "Fatura da Nuvemshop"
        MERCADOPAGO = "mercadopago", "Assinatura Mercado Pago"
        MANUAL = "manual", "Conferido à mão (Pix/boleto)"

    class State(models.TextChoices):
        TRIALING = "trialing", "Em teste"
        ACTIVE = "active", "Em dia"
        PAST_DUE = "past_due", "Em atraso"
        CANCELED = "canceled", "Cancelada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE,
                                  related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    provider = models.CharField(max_length=16, choices=Provider.choices, default=Provider.MANUAL)
    state = models.CharField(max_length=10, choices=State.choices, default=State.TRIALING)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    # Até quando o período pago vai. Vencido sem renovar vira atraso.
    current_period_end = models.DateTimeField(null=True, blank=True)
    # Dias de tolerância depois do vencimento antes de bloquear crédito novo.
    grace_days = models.PositiveSmallIntegerField(default=5)
    external_reference = models.CharField(max_length=120, blank=True, default="")
    canceled_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Assinatura"
        verbose_name_plural = "Assinaturas"
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "external_reference"],
                condition=~models.Q(external_reference=""),
                name="billing_provider_reference_unique",
            ),
        ]

    def __str__(self):
        return f"{self.tenant_id} · {self.get_state_display()}"


class BillingEvent(models.Model):
    """Aviso do provedor, guardado para não processar duas vezes.

    Webhook chega repetido e fora de ordem. A chave do provedor é única aqui, e
    só por isso a gente pode reprocessar sem medo.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=16, choices=Subscription.Provider.choices)
    external_id = models.CharField(max_length=120)
    kind = models.CharField(max_length=40)
    subscription = models.ForeignKey(Subscription, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="events")
    state_before = models.CharField(max_length=10, blank=True, default="")
    state_after = models.CharField(max_length=10, blank=True, default="")
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-received_at",)
        verbose_name = "Aviso de cobrança"
        verbose_name_plural = "Avisos de cobrança"
        constraints = [
            models.UniqueConstraint(fields=["provider", "external_id"],
                                    name="billing_event_unique"),
        ]


class SubscriptionIntent(models.Model):
    """A intenção de assinar, registrada ANTES de o lojista ir ao Mercado Pago.

    Existe por causa de um fato do provedor: no fluxo em que o cartão é
    digitado no checkout do Mercado Pago, quem abre o link é o lojista, e nós
    não participamos da criação da assinatura. Então não temos onde carimbar
    um identificador nosso — o `external_reference` só existe no caminho por
    API, que exige o cartão passar por nós.

    Sem isto, o aviso de "assinatura criada" chegaria sem dizer de qual loja é.
    Com isto, casamos pelo par (e-mail de cobrança, plano) que nós mesmos
    registramos no momento do clique.

    Deliberadamente NÃO adivinhamos: se o par não bate com exatamente uma
    intenção aberta, a assinatura fica sem dono e aparece na retaguarda. Loja
    errada marcada como paga é pior que loja nenhuma.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Aguardando o lojista concluir"
        MATCHED = "matched", "Casada com a assinatura"
        EXPIRED = "expired", "Expirou sem conclusão"

    # Intenção mais velha que isto não casa mais: o lojista desistiu e voltou
    # semanas depois é outro ato, não a continuação deste.
    LIFETIME_DAYS = 7

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE,
                               related_name="subscription_intents")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="intents")
    # Guardado já normalizado: é por ele que o casamento acontece.
    payer_email = models.EmailField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    matched_at = models.DateTimeField(null=True, blank=True)
    preapproval_id = models.CharField(max_length=60, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["payer_email", "plan", "status"])]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tenant_id} quer {self.plan_id} ({self.status})"
