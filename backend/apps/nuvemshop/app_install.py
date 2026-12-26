"""Instalação iniciada na loja de aplicativos da Nuvemshop.

A Nuvemshop manda o lojista de volta para o mesmo endereço de retorno do OAuth,
mas com `code` e **sem** `state`, e sem ninguém logado no Fideliza. O fluxo
antigo exigia um `OAuthAttempt` criado de dentro do painel, amarrado a uma loja
que já existia e a um usuário autenticado: quem clicava "Instalar" na loja de
aplicativos não tinha por onde entrar.

O `code` prova que quem instalou tinha acesso de administrador àquela loja da
Nuvemshop. NÃO prova quem está no navegador. Então aqui a loja do Fideliza
nasce em **rascunho**, sem dono, e só vira de alguém quando essa pessoa entra
(ou cria a conta) e reivindica a instalação.
"""
import logging
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.tenants.models import Tenant
from .models import NuvemshopInstallation, NuvemshopInstallClaim
from .provider import OAuthExchangeError, exchange_code
from .security import OAuthConfigurationError, config, digest, encrypt_token

logger = logging.getLogger(__name__)

CLAIM_TTL = timedelta(hours=1)


def _unique_slug(store_id):
    base = slugify("loja-" + str(store_id))[:40] or "loja"
    slug, suffix = base, 1
    while Tenant.objects.filter(slug=slug).exists():
        suffix += 1
        slug = f"{base}-{suffix}"[:50]
    return slug


def new_claim(tenant, store_id):
    """Token de uso único que o navegador do lojista leva na URL."""
    token = secrets.token_urlsafe(32)
    NuvemshopInstallClaim.objects.update_or_create(
        tenant=tenant,
        defaults={"store_id": store_id, "token_digest": digest(token),
                  "expires_at": timezone.now() + CLAIM_TTL,
                  "claimed_at": None, "claimed_by": None},
    )
    return token


def install_from_app_store(code):
    """Troca o code, prepara a loja em rascunho e devolve para onde mandar o navegador.

    Devolve ("claim", token) para instalação nova, ("known", None) quando a loja
    já pertence a alguém (aí o lojista só precisa entrar) ou ("failed", None).
    Nenhum segredo sai daqui: o token do claim não é credencial da Nuvemshop.
    """
    try:
        cfg = config()
    except OAuthConfigurationError:
        return "failed", None
    try:
        received = exchange_code(code, cfg.client_id, cfg.client_secret)
    except OAuthExchangeError as exc:
        logger.warning("nuvemshop app_install exchange refused reason=%s", exc)
        return "scopes" if "Permissões" in str(exc) else "failed", None
    except OAuthConfigurationError:
        return "failed", None

    store_id = received["store_id"]
    ciphertext = encrypt_token(received["access_token"], cfg.token_keys)
    try:
        with transaction.atomic():
            installed = NuvemshopInstallation.objects.select_for_update().filter(
                client_id=cfg.client_id, store_id=store_id).first()
            if installed is not None:
                # Reinstalação: o token novo vale, mas o dono não muda aqui.
                installed.token_ciphertext = ciphertext
                installed.scope = received["scope"]
                installed.save(update_fields=["token_ciphertext", "scope", "updated_at"])
                claim = NuvemshopInstallClaim.objects.filter(
                    tenant_id=installed.tenant_id, claimed_at__isnull=True).first()
                if claim is None:
                    return "known", None
                # Instalação anterior nunca foi reivindicada: segue sem dono.
                return "claim", new_claim(claim.tenant, store_id)

            tenant = Tenant.objects.create(
                name=f"Loja {store_id}", slug=_unique_slug(store_id),
                platform="nuvemshop", external_store_id=store_id,
                status=Tenant.Status.DRAFT,
            )
            NuvemshopInstallation.objects.create(
                tenant=tenant, client_id=cfg.client_id, store_id=store_id,
                scope=received["scope"], token_ciphertext=ciphertext,
            )
            token = new_claim(tenant, store_id)
        logger.info("nuvemshop app_install tenant_criado store=%s", store_id)
        return "claim", token
    except IntegrityError:
        logger.warning("nuvemshop app_install integridade store=%s", store_id)
        return "failed", None


class ClaimError(Exception):
    """Motivo em português, já pronto para a tela."""


def claim_install(*, token, user, store_name=None):
    """Liga a instalação a quem está logado agora. Uma vez só."""
    from apps.tenants.models import TenantMembership
    if not isinstance(token, str) or not 16 <= len(token) <= 200:
        raise ClaimError("Link de instalação inválido.")
    with transaction.atomic():
        claim = NuvemshopInstallClaim.objects.select_for_update().select_related(
            "tenant").filter(token_digest=digest(token)).first()
        if claim is None:
            raise ClaimError("Link de instalação inválido.")
        if not claim.open_now():
            raise ClaimError("Este link de instalação já foi usado ou venceu. "
                             "Reinstale o aplicativo na sua Nuvemshop para gerar outro.")
        tenant = Tenant.objects.select_for_update().get(pk=claim.tenant_id)
        if TenantMembership.objects.filter(tenant=tenant).exists():
            raise ClaimError("Esta loja já tem responsável.")
        name = (store_name or "").strip()
        if name:
            if not 2 <= len(name) <= 140 or any(ord(c) < 32 for c in name):
                raise ClaimError("Confira o nome da loja.")
            tenant.name = name
        tenant.status = Tenant.Status.ACTIVE
        tenant.save(update_fields=["name", "status", "updated_at"])
        TenantMembership.objects.create(
            tenant=tenant, user=user, role=TenantMembership.Role.OWNER)
        NuvemshopInstallation.objects.filter(tenant=tenant, connected_by__isnull=True).update(
            connected_by=user)
        claim.claimed_at = timezone.now()
        claim.claimed_by = user
        claim.save(update_fields=["claimed_at", "claimed_by"])
    logger.info("nuvemshop app_install reivindicada tenant=%s", tenant.pk)
    return tenant
