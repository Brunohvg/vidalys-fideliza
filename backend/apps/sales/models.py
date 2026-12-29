"""Vendas de múltiplos canais: prova e regras antes de qualquer crédito.

Uma venda aqui é apenas fato operacional; NÃO cria pontos ou dinheiro.
O mesmo registro é referenciado por tenant, canal e documento da origem.
"""
import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q


class SaleRecord(models.Model):
    class Channel(models.TextChoices):
        COUNTER = "counter", "Balcão"
        NUVEMSHOP = "nuvemshop", "Nuvemshop"
        WHATSAPP = "whatsapp", "WhatsApp"
        VIDALYS_FLOW = "vidalys_flow", "Vidalys Flow"

    class State(models.TextChoices):
        AWAITING_MEMBER = "awaiting_member", "Sem participante"
        AWAITING_REVIEW = "awaiting_review", "Conferência pendente"
        VERIFIED_MANUAL = "verified_manual", "Venda manual conferida"
        REJECTED = "rejected", "Rejeitada"

    class OrderStatus(models.TextChoices):
        PENDING = "pending", "Pendente (informado)"
        PAID = "paid", "Pago (informado; não conciliado)"
        CANCELLED = "cancelled", "Cancelado"
        REFUNDED = "refunded", "Estornado"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="sales_records")
    participant = models.ForeignKey(
        "participants.ProgramParticipant", on_delete=models.PROTECT,
        null=True, blank=True, related_name="sales_records",
    )
    channel = models.CharField(max_length=16, choices=Channel.choices)
    external_reference = models.CharField(max_length=80)
    # Compras de canais externos começam com elegibilidade NÃO verificada (0).
    eligible_amount_cents = models.PositiveBigIntegerField()
    reported_total_cents = models.PositiveBigIntegerField(default=0)
    order_status = models.CharField(
        max_length=12, choices=OrderStatus.choices, default=OrderStatus.PENDING,
    )
    source_order_key = models.CharField(max_length=64, blank=True, default="")
    reported_contact_digest = models.CharField(max_length=64, blank=True, default="")
    # Celular informado no balcão para venda sem cliente (HMAC por loja). Não é prova.
    counter_phone_digest = models.CharField(max_length=64, blank=True, default="")
    customer_profile = models.ForeignKey(
        "customers.CustomerProfile", on_delete=models.PROTECT,
        null=True, blank=True, related_name="channel_sales",
    )
    status_changed_at = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="BRL", editable=False)
    reported_paid_at = models.DateTimeField(null=True, blank=True)
    evidence_reference = models.CharField(max_length=80, blank=True, default="")
    state = models.CharField(max_length=24, choices=State.choices, default=State.AWAITING_REVIEW)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="submitted_manual_sales",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="reviewed_manual_sales",
    )
    review_note = models.CharField(max_length=240, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # Venda apagada pela loja (lançamento errado, teste...): some das listas e dos resultados;
    # o que ela gerou ou usou de saldo é desfeito no ledger, que nunca apaga nada.
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    removed_reason = models.CharField(max_length=240, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "channel", "external_reference"],
                name="sales_unique_channel_document",
            ),
            models.CheckConstraint(
                condition=Q(eligible_amount_cents__gte=0),
                name="sales_nonnegative_eligible_amount",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "state", "created_at"], name="sales_tenant_state_idx"),
        ]


class SaleEventReceipt(models.Model):
    """Histórico append-only de recepção. Evento 'paid' NÃO comprova captura no PSP."""

    class Outcome(models.TextChoices):
        APPLIED = "applied", "Estado aplicado"
        IGNORED = "ignored", "Notificação antiga ou inválida para avançar estado"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    sale = models.ForeignKey(SaleRecord, on_delete=models.PROTECT, related_name="inbound_events")
    channel = models.CharField(max_length=24)
    source_event_id = models.CharField(max_length=80, blank=True, default="")
    idempotency_key = models.CharField(max_length=64, unique=True)
    payload_digest = models.CharField(max_length=64)
    reported_status = models.CharField(max_length=12, choices=SaleRecord.OrderStatus.choices)
    reported_total_cents = models.PositiveBigIntegerField()
    outcome = models.CharField(max_length=12, choices=Outcome.choices)
    occurred_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "channel", "source_event_id"],
                condition=~Q(source_event_id=""),
                name="sales_source_event_once",
            ),
        ]
        indexes = [
            models.Index(fields=["sale", "received_at"], name="sales_inbox_sale_idx"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Evento de venda é imutável.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Evento de venda não pode ser excluído.")


class PointRuleDraft(models.Model):
    """Simulação versionada da regra. Não concede pontos e não é uma regra ativa."""
    tenant = models.OneToOneField(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="point_rule_draft",
    )
    version = models.PositiveIntegerField(default=1)
    points = models.PositiveIntegerField(default=1)
    per_cents = models.PositiveIntegerField(default=100)
    hold_days = models.PositiveSmallIntegerField(default=7)
    validity_days = models.PositiveSmallIntegerField(default=180)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="saved_point_rules",
    )
    updated_at = models.DateTimeField(auto_now=True)


class DiscountRewardDraft(models.Model):
    """Catálogo do clube: visibilidade pública não autoriza uso financeiro."""
    class PublicationStatus(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        PUBLISHED = "published", "Publicado para consulta"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="discount_reward_drafts")
    title = models.CharField(max_length=100)
    points_cost = models.PositiveIntegerField()
    discount_cents = models.PositiveIntegerField()
    min_order_cents = models.PositiveIntegerField(default=0)
    max_redemptions = models.PositiveIntegerField(default=100)
    # Redeem unit explicitly belongs to the catalog, never chosen by voucher input.
    redemption_unit = models.CharField(max_length=8, choices=[
        ("points", "Pontos"), ("cashback", "Cashback (centavos)"),
    ], default="points")
    valid_from = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    allowed_channels = models.CharField(max_length=100, default="counter,vidalys_flow")
    publication_status = models.CharField(
        max_length=12, choices=PublicationStatus.choices, default=PublicationStatus.DRAFT,
    )
    published_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="discount_reward_drafts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(points_cost__gt=0), name="reward_draft_points_positive"),
            models.CheckConstraint(condition=Q(discount_cents__gt=0), name="reward_draft_discount_positive"),
        ]


class PointCampaignDraft(models.Model):
    """Campanha de pontos bônus. Publicar só mostra a oferta no Meu Clube:
    nunca credita pontos nem envia mensagens enquanto a carteira estiver travada."""
    class Goal(models.TextChoices):
        SECOND = "second_purchase", "Segunda compra"
        REACTIVATION = "reactivation", "Recuperar clientes"
        RECURRENCE = "recurrence", "Estimular recorrência"
        NEAR_REWARD = "near_reward", "Quase lá"
        MULTIPLIER = "multiplier", "Pontos em dobro"
        BIRTHDAY = "birthday", "Aniversário"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="point_campaign_drafts")
    goal = models.CharField(max_length=24, choices=Goal.choices)
    bonus_points = models.PositiveIntegerField()
    max_customers = models.PositiveIntegerField()
    title = models.CharField(max_length=80, blank=True, default="")
    message = models.CharField(max_length=180, blank=True, default="")
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    window_days = models.PositiveSmallIntegerField(default=30)
    inactive_days = models.PositiveSmallIntegerField(default=60)
    near_points = models.PositiveIntegerField(default=100)
    multiplier = models.PositiveSmallIntegerField(default=2)
    holdout_percent = models.PositiveSmallIntegerField(default=10)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="point_campaign_drafts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(bonus_points__gt=0), name="point_campaign_bonus_positive"),
            models.CheckConstraint(condition=Q(max_customers__gt=0), name="point_campaign_max_customers_positive"),
            models.CheckConstraint(condition=Q(holdout_percent__lte=50), name="point_campaign_holdout_max"),
        ]


class SaleManualLinkAudit(models.Model):
    """Trilha única e append-only: vínculo de uma venda sem cliente no balcão."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.OneToOneField(
        SaleRecord, on_delete=models.PROTECT, related_name="manual_identity_link",
    )
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    participant = models.ForeignKey(
        "participants.ProgramParticipant", on_delete=models.PROTECT,
    )
    profile = models.ForeignKey(
        "customers.CustomerProfile", on_delete=models.PROTECT,
    )
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
    )
    linked_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Auditoria de vínculo não pode ser alterada.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Auditoria de vínculo não pode ser removida.")


class CounterPilot(models.Model):
    """Clube de pontos/giftback de UMA loja: o lojista liga, pausa e define os tetos aqui.

    O modo de operação (teste ou comercial) só muda pelo comando `set_store_operation`
    (superusuário). Regras e limites de cada modo: apps/sales/policy.py.
    """
    class OperationMode(models.TextChoices):
        TEST = "test", "Teste"
        COMMERCIAL = "commercial", "Comercial"

    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.PROTECT, related_name="counter_pilot")
    active = models.BooleanField(default=False)
    operation_mode = models.CharField(max_length=12, choices=OperationMode.choices, default=OperationMode.TEST)
    commercial_at = models.DateTimeField(null=True, blank=True)
    commercial_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    per_sale_cap_points = models.PositiveIntegerField(default=1500)
    budget_points = models.PositiveIntegerField(default=50000)
    # Canais do clube. Lojas Nuvemshop começam só no site; balcão é ligado à parte.
    counter_enabled = models.BooleanField(default=False)
    # Site (Nuvemshop): ganhar em pedido pago e resgatar por cupom único.
    online_earning = models.BooleanField(default=True)
    online_coupons = models.BooleanField(default=True)
    coupon_combines = models.BooleanField(default=False)
    coupons_paused = models.BooleanField(default=False)
    activated_at = models.DateTimeField(null=True, blank=True)
    paused_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="counter_pilots")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(per_sale_cap_points__gt=0), name="counter_pilot_cap_positive"),
            models.CheckConstraint(condition=Q(budget_points__gt=0), name="counter_pilot_budget_positive"),
        ]


class CounterRedemption(models.Model):
    """Vale usado no balcão. Pontos ficam reservados até a conferência:
    confirmar consome, recusar ou desfazer devolve ao saldo."""
    class State(models.TextChoices):
        RESERVED = "reserved", "Reservado"
        REDEEMED = "redeemed", "Usado"
        CANCELLED = "cancelled", "Devolvido"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    sale = models.OneToOneField(SaleRecord, on_delete=models.PROTECT, related_name="counter_redemption")
    participant = models.ForeignKey("participants.ProgramParticipant", on_delete=models.PROTECT)
    # Vazio no modo giftback: o "vale" é o próprio crédito em reais.
    reward = models.ForeignKey(DiscountRewardDraft, on_delete=models.PROTECT, null=True, blank=True)
    points = models.PositiveIntegerField()
    discount_cents = models.PositiveIntegerField()
    # [{"lot": "<uuid>", "amount": 123}] — de onde os pontos foram reservados.
    allocations = models.JSONField(default=list)
    state = models.CharField(max_length=10, choices=State.choices, default=State.RESERVED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="counter_redemptions")
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(points__gt=0), name="counter_redemption_points_positive"),
            models.CheckConstraint(condition=Q(discount_cents__gt=0), name="counter_redemption_discount_positive"),
        ]


class ProgramMode(models.Model):
    """Como o clube devolve valor ao cliente: pontos com recompensas OU giftback em reais.

    Um modo por loja. No giftback, cada compra conferida vira crédito em centavos
    (1 unidade do ledger de pontos = R$ 0,01), com teto, validade curta e pedido mínimo
    para usar. Trocar de modo não apaga saldos já emitidos.
    """
    class Mode(models.TextChoices):
        POINTS = "points", "Pontos"
        GIFTBACK = "giftback", "Giftback"

    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.PROTECT, related_name="program_mode")
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.POINTS)
    giftback_bps = models.PositiveIntegerField(default=1000)          # 10%
    giftback_cap_cents = models.PositiveIntegerField(default=2000)    # R$ 20 por compra
    giftback_min_order_cents = models.PositiveIntegerField(default=8000)  # usar em compra de R$ 80+
    giftback_validity_days = models.PositiveSmallIntegerField(default=30)
    giftback_hold_days = models.PositiveSmallIntegerField(default=7)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="program_modes")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(giftback_bps__gte=100) & Q(giftback_bps__lte=3000), name="program_mode_bps_range"),
            models.CheckConstraint(condition=Q(giftback_cap_cents__gt=0), name="program_mode_cap_positive"),
            models.CheckConstraint(condition=Q(giftback_validity_days__gte=7), name="program_mode_validity_min"),
        ]


class CreditNotice(models.Model):
    """Um aviso por lote e por tipo: impede e-mail repetido de "liberou" ou "vence em breve"."""
    class Kind(models.TextChoices):
        RELEASED = "released", "Liberado"
        EXPIRING = "expiring", "Vencendo"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE)
    lot = models.ForeignKey("points.PointLot", on_delete=models.CASCADE, related_name="notices")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    emailed = models.BooleanField(default=False)  # False: sem consentimento/e-mail confirmado
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lot", "kind"], name="credit_notice_once_per_lot")]


class OnlineCoupon(models.Model):
    """Cupom único da cliente na Nuvemshop (uso máximo 1, pedido mínimo, validade).

    O saldo fica RESERVADO no ledger enquanto o cupom existe: usado no site vira
    resgate; cancelado, vencido ou trocado pelo uso no caixa devolve a reserva.
    """
    class State(models.TextChoices):
        ISSUING = "issuing", "Criando"
        ISSUED = "issued", "Disponível"
        USED = "used", "Usado"
        CANCELLED = "cancelled", "Cancelado"
        EXPIRED = "expired", "Vencido"
        FAILED = "failed", "Falhou"
        UNCERTAIN = "uncertain", "Confirmando"

    class Source(models.TextChoices):
        GIFTBACK = "giftback", "Crédito de giftback"
        REWARD = "reward", "Recompensa de pontos"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    participant = models.ForeignKey("participants.ProgramParticipant", on_delete=models.PROTECT, related_name="online_coupons")
    source = models.CharField(max_length=10, choices=Source.choices)
    reward = models.ForeignKey(DiscountRewardDraft, on_delete=models.PROTECT, null=True, blank=True)
    code = models.CharField(max_length=40, unique=True)
    remote_id = models.CharField(max_length=40, blank=True, default="")
    apply_url = models.URLField(max_length=300, blank=True, default="")
    points = models.PositiveIntegerField()
    discount_cents = models.PositiveIntegerField()
    min_order_cents = models.PositiveIntegerField(default=0)
    combines = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    allocations = models.JSONField(default=list)
    state = models.CharField(max_length=10, choices=State.choices, default=State.ISSUING)
    used_order_id = models.CharField(max_length=40, blank=True, default="")
    # Trilha curta do que aconteceu com o cupom (criação incerta, conferência, uso tardio...). Sem PII.
    audit = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "state", "expires_at"], name="online_coupon_state_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(points__gt=0), name="online_coupon_points_positive"),
            models.CheckConstraint(condition=Q(discount_cents__gt=0), name="online_coupon_discount_positive"),
        ]

class ClubTier(models.Model):
    """Nível VIP da loja. Definição ÚNICA, usada pelos dois caminhos de crédito.

    Existia um LoyaltyTier em apps.loyalty, preso a uma LoyaltyRule e alimentado
    por LoyaltyGrant. O caminho que roda hoje grava SaleRecord, nunca
    LoyaltyGrant, então aquele nível jamais se movia — e quando o caminho com
    prova de PSP fosse ligado, as duas definições discordariam sobre o nível da
    mesma cliente. Dois lugares para responder "que nível ela tem?" é um bug
    esperando a data.

    Este modelo é a resposta única. Fica em apps.sales porque a dependência
    entre os apps já corre nesse sentido (loyalty importa sales, não o
    contrário), e porque é aqui que vive o histórico de gasto.

    O multiplicador entra ANTES do teto por venda: o teto continua sendo a
    última palavra, e nível nenhum fura orçamento.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="club_tiers")
    name = models.CharField(max_length=40)
    # Gasto acumulado nos últimos 365 dias para entrar no nível.
    minimum_spend_cents = models.PositiveBigIntegerField()
    # 10000 = 1x. Teto de 3x espelha a trava já provada do motor antigo.
    multiplier_bps = models.PositiveIntegerField(default=10000)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="club_tiers",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["minimum_spend_cents", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "minimum_spend_cents"], name="club_tier_threshold_once",
            ),
            models.CheckConstraint(
                condition=Q(multiplier_bps__gte=10000, multiplier_bps__lte=30000),
                name="club_tier_multiplier_range",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.multiplier_bps / 10000:g}x)"

    def _in_use(self):
        """Há concessão com prova de PSP emitida sob as faixas desta loja.

        Mesmo escopo da trava que existia no LoyaltyTier. No caminho do
        balcão não há LoyaltyGrant, então o lojista continua ajustando as
        faixas livremente — e os saldos já emitidos seguem valendo, porque
        cada lote guarda a própria versão de regra. Já onde houve concessão
        verificada, mexer na faixa reescreveria a base de um pagamento que
        já aconteceu. Import adiado: apps.loyalty importa apps.sales, e o
        caminho inverso só pode existir em tempo de execução.
        """
        from apps.loyalty.models import LoyaltyGrant
        return LoyaltyGrant.objects.filter(rule__tenant_id=self.tenant_id).exists()

    def save(self, *args, **kwargs):
        if not self._state.adding and self._in_use():
            previous = type(self).objects.get(pk=self.pk)
            names = ("tenant_id", "name", "minimum_spend_cents", "multiplier_bps")
            if any(getattr(self, name) != getattr(previous, name) for name in names):
                raise ValueError("Nível VIP com concessão emitida é imutável.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self._in_use():
            raise ValueError("Nível VIP com concessão emitida não pode ser removido.")
        return super().delete(*args, **kwargs)


# Convite na vitrine, configurado pelo lojista. Ver storefront_models.
from .storefront_models import StorefrontPromo  # noqa: E402,F401

# Indicação: a cliente traz uma amiga, as duas ganham. Ver referral_models.
from .referral_models import Referral, ReferralCode, ReferralProgram  # noqa: E402,F401
