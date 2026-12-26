"""Registros de autorização OAuth; tokens são armazenados apenas cifrados."""
import uuid
from django.conf import settings
from django.db import models


class OAuthAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    state_digest = models.CharField(max_length=64, unique=True)
    session_digest = models.CharField(max_length=64)
    client_id = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["expires_at"], name="nuv_oauth_exp_idx")]


class NuvemshopInstallation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE,
                                  related_name="nuvemshop_installation")
    client_id = models.CharField(max_length=64)
    store_id = models.CharField(max_length=64)
    token_ciphertext = models.TextField()
    scope = models.CharField(max_length=240)
    connected_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                     on_delete=models.SET_NULL)
    connected_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["client_id", "store_id"], name="nuv_unique_app_store"
        )]

# Registro de notificações obrigatórias LGPD.
from .privacy_models import PrivacyWebhookRequest  # noqa: E402,F401

# Recebimento mínimo dos avisos de pedido, sem efeito financeiro.
from .order_webhook_models import OrderWebhookEvent  # noqa: E402,F401


class NuvemshopCouponIntent(models.Model):
    """Um único cupom externo por voucher; sem código bearer em texto puro."""
    class State(models.TextChoices):
        PREPARED = "prepared", "Preparado"
        UNCERTAIN = "uncertain", "Resultado HTTP desconhecido"
        ISSUED = "issued", "Criado no provedor"
        APPLIED = "applied_pending_proof", "Aplicado, captura não comprovada"
        SETTLED = "settled", "Baixa financeira validada"
        REVOKING = "revoking", "Revogação externa em progresso"
        REVOKED = "revoked", "Revogação externa confirmada"
        OWNERSHIP_VIOLATION = "ownership_violation", "Possível uso por terceiro"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    voucher = models.OneToOneField("loyalty.LoyaltyVoucher",
        on_delete=models.PROTECT, related_name="nuvemshop_coupon")
    store_id = models.CharField(max_length=64)
    encrypted_code = models.TextField()
    code_sha256 = models.CharField(max_length=64, unique=True)
    remote_coupon_id = models.CharField(max_length=64, blank=True, default="")
    verified_unused_at = models.DateTimeField(null=True, blank=True)
    order_id = models.CharField(max_length=32, blank=True, default="")
    state = models.CharField(max_length=24, choices=State.choices,
                             default=State.PREPARED)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "order_id"],
                condition=~models.Q(order_id=""),
                name="nuv_pilot_one_coupon_per_order",
            ),
        ]


class NuvemshopCouponOwnershipIncident(models.Model):
    """Security event for a paid order with unverifiable coupon ownership.

    Never persist CPF, phone, email, cookie, OAuth token or bearer coupon code.
    An issuer is blocked until an authorized manual review marks reviewed_at.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    intent = models.OneToOneField(
        NuvemshopCouponIntent, on_delete=models.PROTECT,
        related_name="ownership_incident",
    )
    order_digest = models.CharField(max_length=64)
    reason = models.CharField(max_length=32, default="identity_mismatch")
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "reviewed_at"], name="coupon_incident_review_idx"),
        ]


class NuvemshopOrderRecheck(models.Model):
    """Resultado mínimo da reconsulta OAuth, sem PII ou prova PSP inventada."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.OneToOneField("nuvemshop.OrderWebhookEvent",
        on_delete=models.PROTECT, related_name="order_recheck")
    status = models.CharField(max_length=24, default="pending")
    summary_digest = models.CharField(max_length=64, blank=True, default="")
    checked_at = models.DateTimeField(null=True, blank=True)


class NuvemshopCouponRevocationAudit(models.Model):
    """Append-only proof: delete plus GET provider confirming unusable."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intent = models.OneToOneField(NuvemshopCouponIntent,
                                  on_delete=models.PROTECT, related_name="revocation_proof")
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    reason = models.CharField(max_length=24, choices=[
        ("expired", "Voucher expirou"),
        ("cancelled_unpaid", "Pedido cancelado sem prova de captura"),
    ])
    remote_id = models.CharField(max_length=64)
    confirmed_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Prova de revogação é imutável")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Prova de revogação não pode ser excluída")


class NuvemshopInstallClaim(models.Model):
    """Instalação iniciada na loja de aplicativos da Nuvemshop, à espera de dono.

    O `code` que a Nuvemshop manda prova que quem instalou tinha acesso de
    administrador àquela loja. NÃO prova quem está no navegador. Então a loja
    nasce em rascunho e só vira do lojista quando ele entra ou cria a conta e
    reivindica a instalação: é aí que nasce o vínculo usuário → loja.

    Uso único, com validade curta. O digest guarda o token; o token em si só
    existe na URL que o navegador do lojista recebeu.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE,
                                  related_name="nuvemshop_install_claim")
    store_id = models.CharField(max_length=64)
    token_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["expires_at"], name="nuv_claim_exp_idx")]

    def open_now(self, now=None):
        from django.utils import timezone as _tz
        return self.claimed_at is None and self.expires_at > (now or _tz.now())
