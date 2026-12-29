"""OAuth restrito e leitura de amostra: não cria nem altera produtos ou créditos."""
import logging
import secrets
from django.conf import settings
from .scopes import has_product_access, has_customer_access, has_order_access
from datetime import timedelta
from urllib.parse import quote, urlsplit

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Upper
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.client import CatalogReadError, read_products_page
from apps.catalog.reconciliation import InvalidSnapshot, normalize_products, reconcile_products
from apps.costs.models import CostItem
from apps.tenants.models import Tenant, TenantMembership
from .models import NuvemshopInstallation, OAuthAttempt
from .order_readonly import REFUSED_DETAIL
from .app_install import ClaimError, claim_install, install_from_app_store
from .provider import OAuthExchangeError, exchange_code
from .security import (AUTHORIZE_HOST, OAuthConfigurationError, config,
                       decrypt_token, digest, encrypt_token)


logger = logging.getLogger(__name__)

def member_for(user, tenant_id):
    return get_object_or_404(
        TenantMembership.objects.select_related("tenant"),
        user=user, tenant_id=tenant_id,
    )


def _owner_admin(member):
    return member.role in (TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN)


def _safe_result(status, tenant_id=None):
    # Não transportar code/state/token para HTML, redirect ou histórico do navegador.
    response = HttpResponse(status=303)
    response["Location"] = "/app/configuracoes?nuvemshop=" + status + (
        "&nuvemshop_tenant=" + str(tenant_id) if tenant_id else ""
    )
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


class NuvemshopStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, tenant_id):
        member=member_for(request.user, tenant_id)
        tenant=member.tenant
        installed=NuvemshopInstallation.objects.filter(tenant=tenant).first()
        try:
            cfg=config()
            configured=True
        except OAuthConfigurationError:
            cfg,configured=None,False
        # Um único cálculo para todos os indicadores do painel.
        connected=bool(
            configured and installed
            and installed.client_id==cfg.client_id
            and installed.store_id==tenant.external_store_id
        )
        scope_granted=bool(installed and has_customer_access(
            installed.scope,customer_preview_enabled=True,
        ))
        catalog_scope_granted=bool(installed and has_product_access(installed.scope))
        # Um registro de OAuth nao prova que o access_token continua aceito:
        # a Nuvemshop pode revogar a instalacao ou substituir o token.
        # A prova de acesso requer um GET autentico da propria loja.
        if tenant.status != Tenant.Status.ACTIVE:
            next_step="activate_tenant"
        elif not configured:
            next_step="configure_app"
        elif not connected:
            next_step="authorize_store"
        elif not catalog_scope_granted:
            next_step="grant_read_products_and_reinstall"
        else:
            next_step="verify_catalog_with_live_get"
        ready_for_customer_match=bool(
            connected and scope_granted
            and tenant.status==Tenant.Status.ACTIVE
            and settings.FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED
        )
        response=Response({
            "customer_matching":{
                "preview_enabled":settings.FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED,
                "customer_scope_granted":scope_granted,
                "read_only_preview_available":ready_for_customer_match,
                "requires_partner_portal_scope_and_reinstallation":not scope_granted,
                "will_activate_participants":False,
                "participant_approval_available":bool(
                    ready_for_customer_match and settings.FIDELIZA_PARTICIPANT_APPROVAL_ENABLED
                ),
                "automatic_linking_available":bool(
                    ready_for_customer_match and settings.FIDELIZA_AUTO_CUSTOMER_LINK_ENABLED
                    and settings.FIDELIZA_EMAIL_DELIVERY_ENABLED
                ),
                "will_credit_cashback":False,
            },
            "order_verification":{
                "order_scope_granted":bool(installed and has_order_access(installed.scope,preview_enabled=True)),
                "preview_enabled":settings.FIDELIZA_NUVEMSHOP_ORDERS_PREVIEW_ENABLED,
                "read_only_preview_available":bool(
                    connected and tenant.status==Tenant.Status.ACTIVE and
                    settings.FIDELIZA_NUVEMSHOP_ORDERS_PREVIEW_ENABLED and
                    has_order_access(installed.scope, preview_enabled=True)
                ),
                "live_cashback_enabled":False,
                "signed_event_inbox_enabled":settings.FIDELIZA_NUVEMSHOP_ORDER_WEBHOOKS_ENABLED,
                "event_receipt_does_not_verify_payment":True,
            },
            "configured":configured,
            "connected":connected,
            "connection_check":{
                "next_step":next_step,
                "installation_recorded":connected,
                "catalog_scope_granted":catalog_scope_granted,
                "live_access_checked":False,
                "live_access_check_available":bool(
                    connected and tenant.status==Tenant.Status.ACTIVE
                    and catalog_scope_granted
                ),
                "permissions_must_be_changed_in_partner_portal":(
                    connected and not catalog_scope_granted
                ),
                "reinstallation_required_after_scope_change":(
                    connected and not catalog_scope_granted
                ),
            },
            "store_id":installed.store_id if installed else None,
            "scope":installed.scope if installed else None,
            # Eram constantes da fase só-leitura e nenhuma tela as consome;
            # ficaram afirmando que a loja é somente leitura enquanto o app
            # cria cupom de verdade, com write_coupons. O valor passa a dizer
            # o que o escopo concedido permite.
            "mode":"read_write_coupons" if (installed and "write_coupons" in (installed.scope or "")) else "read_only",
            "ready_for_write":bool(installed and "write_coupons" in (installed.scope or "")),
        })
        response["Cache-Control"]="no-store"
        return response


class OAuthStartView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, tenant_id):
        member = member_for(request.user, tenant_id)
        if not _owner_admin(member):
            return Response({"detail": "Somente proprietário/administrador pode conectar a loja."}, status=403)
        if member.tenant.status == Tenant.Status.SUSPENDED:
            return Response({"detail": "Uma loja suspensa não pode iniciar nova conexão."}, status=409)
        try:
            cfg = config()
        except OAuthConfigurationError:
            return Response({"detail": "A conexão OAuth não está configurada no servidor."}, status=503)
        if not request.is_secure():
            return Response({"detail": "OAuth exige conexão HTTPS."}, status=403)
        if request.get_host() != urlsplit(cfg.callback_url).netloc:
            return Response({"detail": "Domínio da integração não confere com o callback configurado."}, status=400)
        if not request.session.session_key:
            request.session.save()
        session_key = request.session.session_key
        if not session_key:
            return Response({"detail": "Sessão inválida."}, status=403)

        throttle_key = f"fideliza:oauth:start:{tenant_id}:{request.user.pk}"
        if not cache.add(throttle_key, 1, timeout=8):
            return Response({"detail": "Nova tentativa disponível em alguns segundos."}, status=429)

        nonce = secrets.token_urlsafe(32)
        now = timezone.now()
        OAuthAttempt.objects.filter(
            tenant_id=tenant_id, expires_at__lt=now - timedelta(days=1)
        ).delete()
        OAuthAttempt.objects.create(
            user=request.user, tenant=member.tenant,
            state_digest=digest(nonce), session_digest=digest(session_key),
            client_id=cfg.client_id, expires_at=now + timedelta(minutes=5),
        )
        response = Response({
            "authorize_url": f"{AUTHORIZE_HOST}/apps/{cfg.client_id}/authorize?state={quote(nonce)}",
            "expires_in_seconds": 300, "mode": "read_products_only",
        })
        response["Cache-Control"] = "no-store"
        return response


def _queue_webhooks(tenant_id):
    try:
        from .tasks import ensure_order_webhooks
        ensure_order_webhooks.delay(str(tenant_id))
    except Exception:
        logger.warning("nuvemshop order_webhooks enqueue_failed tenant=%s", tenant_id)


def _install_result(status, token=None):
    """Instalação pela loja de aplicativos: o navegador vai para a tela de posse."""
    response = HttpResponse(status=303)
    if status == "claim":
        response["Location"] = "/instalar?reivindicacao=" + quote(token, safe="")
    else:
        response["Location"] = "/instalar?resultado=" + status
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@never_cache
@require_GET
def oauth_callback(request):
    # O redirecionamento da Nuvemshop é GET; state fornece proteção CSRF própria.
    state = request.GET.get("state", "")
    code = request.GET.get("code", "")
    if not state:
        # Veio da loja de aplicativos: só `code`, sem state e sem ninguém logado.
        # A loja nasce em rascunho e espera dono; nada é concedido aqui.
        if not request.is_secure() or not (6 <= len(code) <= 1024):
            return _install_result("failed")
        try:
            if request.get_host() != urlsplit(config().callback_url).netloc:
                return _install_result("failed")
        except OAuthConfigurationError:
            return _install_result("failed")
        status, token = install_from_app_store(code)
        return _install_result(status, token)
    if not request.user.is_authenticated or not request.is_secure():
        return _safe_result("failed")
    if not (16 <= len(state) <= 200 and 6 <= len(code) <= 1024):
        return _safe_result("failed")
    try:
        cfg = config()
        if request.get_host() != urlsplit(cfg.callback_url).netloc:
            return _safe_result("failed")
        with transaction.atomic():
            attempt = OAuthAttempt.objects.select_for_update().select_related("tenant").get(
                state_digest=digest(state)
            )
            if (attempt.consumed_at is not None
                or attempt.expires_at <= timezone.now()
                or attempt.user_id != request.user.pk
                or attempt.client_id != cfg.client_id
                or not request.session.session_key
                or attempt.session_digest != digest(request.session.session_key)
                or not TenantMembership.objects.filter(
                    user=request.user, tenant_id=attempt.tenant_id,
                    role__in=[TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN],
                ).exists()):
                return _safe_result("failed")
            # Consumir uma única vez, ANTES de trocar o code na rede.
            attempt.consumed_at = timezone.now()
            attempt.save(update_fields=["consumed_at"])
    except (OAuthAttempt.DoesNotExist, OAuthConfigurationError):
        return _safe_result("failed")

    try:
        received = exchange_code(code, cfg.client_id, cfg.client_secret)
        ciphertext = encrypt_token(received["access_token"], cfg.token_keys)
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(pk=attempt.tenant_id)
            if tenant.platform not in ("independent", "nuvemshop") or tenant.status == Tenant.Status.SUSPENDED:
                return _safe_result("failed")
            if tenant.external_store_id and tenant.external_store_id != received["store_id"]:
                return _safe_result("failed")
            if NuvemshopInstallation.objects.filter(
                client_id=cfg.client_id, store_id=received["store_id"]
            ).exclude(tenant_id=tenant.pk).exists():
                return _safe_result("failed")
            installed = NuvemshopInstallation.objects.select_for_update().filter(tenant=tenant).first()
            if installed:
                if (installed.client_id != cfg.client_id or
                        installed.store_id != received["store_id"]):
                    return _safe_result("failed")
                installed.token_ciphertext = ciphertext
                installed.scope = received["scope"]
                installed.connected_by = request.user
                installed.save(update_fields=[
                    "token_ciphertext", "scope", "connected_by", "updated_at"
                ])
            else:
                NuvemshopInstallation.objects.create(
                    tenant=tenant, client_id=cfg.client_id,
                    store_id=received["store_id"], scope=received["scope"],
                    token_ciphertext=ciphertext, connected_by=request.user,
                )
            # A plataforma só muda quando OAuth e token da própria loja
            # foram validados e persistidos com êxito.
            if tenant.platform != "nuvemshop" or not tenant.external_store_id:
                tenant.platform = "nuvemshop"
                tenant.external_store_id = received["store_id"]
                tenant.save(update_fields=["platform", "external_store_id", "updated_at"])
            # Sem os avisos de pedido a loja nunca informa pago/cancelado: cadastra o que faltar,
            # no worker isolado, depois de gravar a instalação. Falha aqui não desfaz a conexão.
            if getattr(settings, "FIDELIZA_NUVEMSHOP_ORDER_WEBHOOKS_ENABLED", False):
                transaction.on_commit(lambda: _queue_webhooks(tenant.pk))
        return _safe_result("connected", attempt.tenant_id)
    except OAuthExchangeError as exc:
        logger.warning("nuvemshop oauth exchange refused tenant=%s reason=%s", attempt.tenant_id, exc)
        # O app pediu permissões de escrita: a Nuvemshop já trocou o token, mas
        # o sistema não guarda credencial com mais poder do que o aprovado.
        return _safe_result("scopes" if "Permissões" in str(exc) else "failed")
    except (OAuthConfigurationError, IntegrityError, Tenant.DoesNotExist):
        return _safe_result("failed")


class InstallClaimView(APIView):
    """Quem acabou de instalar pela loja de aplicativos assume a loja.

    Exige sessão: o vínculo nasce da pessoa autenticada agora, não do `code`.
    O link é de uso único e vence em uma hora.
    """
    permission_classes = [IsAuthenticated]
    http_method_names = ["post", "options"]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"token", "store_name"}:
            return Response({"detail": "Dados da instalação inválidos."}, status=400)
        try:
            tenant = claim_install(token=data.get("token"), user=request.user,
                                   store_name=data.get("store_name"))
        except ClaimError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response({
            "tenant_id": str(tenant.pk), "store_slug": tenant.slug,
            "store_name": tenant.name, "store_id": tenant.external_store_id,
        }, status=201)


class LiveCatalogPreviewView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, tenant_id):
        member = member_for(request.user, tenant_id)
        try:
            cfg = config()
        except OAuthConfigurationError:
            return Response({"detail": "A integração está desconfigurada."}, status=503)
        installed = NuvemshopInstallation.objects.filter(
            tenant_id=tenant_id, client_id=cfg.client_id
        ).first()
        if (not installed or not has_product_access(installed.scope,
                customer_preview_enabled=settings.FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED) or
                member.tenant.external_store_id != installed.store_id):
            return Response({"detail": "Conecte esta loja com a permissão read_products."}, status=409)

        raw_page = request.query_params.get("page", "1")
        if len(raw_page) > 5 or not raw_page.isascii() or not raw_page.isdecimal():
            return Response({"detail": "Página inválida."}, status=400)
        page = int(raw_page)
        if not 1 <= page <= 10000:
            return Response({"detail": "Página fora do limite."}, status=400)

        throttle_key = f"fideliza:nuvemshop:preview:{tenant_id}"
        if not cache.add(throttle_key, 1, timeout=15):
            return Response({"detail": "Consulta recente. Aguarde antes de atualizar."}, status=429)
        try:
            token = decrypt_token(installed.token_ciphertext, cfg.token_keys)
            products = read_products_page(
                store_id=int(installed.store_id), access_token=token,
                user_agent=cfg.user_agent, page=page, per_page=3,
            )
            if not products:
                return Response({
                    "mode": "read_only", "source": "nuvemshop_live_read_only",
                    "page": page, "empty": True, "items": [],
                    "summary": {"products": 0, "variants": 0},
                    "writes_performed": 0, "automatically_approved": False,
                })
            rows = normalize_products(products)
            ids = {r["variant_id"] for r in rows}
            skus = {r["sku"] for r in rows if r["sku"]}
            local = list(
                CostItem.objects.filter(tenant_id=tenant_id)
                .annotate(normalized_sku=Upper("sku"))
                .filter(Q(external_variant_id__in=ids) | Q(normalized_sku__in=skus))
                .only("id", "external_variant_id", "sku", "reference",
                      "unit_cost_cents", "selling_price_cents", "verified_at")
            )
            result = reconcile_products(products, local)
            result["source"] = "nuvemshop_live_read_only"
            result["page"] = page
            result["empty"] = False
            result["warnings"] = [
                "Leitura ao vivo de apenas três produtos da loja autorizada.",
                "Custo da API pode estar ausente; nenhum dado local foi alterado.",
                "Conciliação e vínculos exigem revisão humana antes de importar.",
            ]
            response = Response(result)
            response["Cache-Control"] = "no-store"
            return response
        except OAuthConfigurationError:
            return Response({"detail": "Chave de token indisponível."}, status=503)
        except CatalogReadError as exc:
            logger.warning("nuvemshop catalog preview failed tenant=%s reason=%s", tenant_id, exc)
            if "(HTTP 401)" in str(exc) or "(HTTP 403)" in str(exc):
                return Response({"detail": REFUSED_DETAIL, "reconnect_required": True}, status=409)
            return Response({"detail": "Falha na leitura da Nuvemshop; tente novamente."}, status=502)
        except InvalidSnapshot:
            return Response({"detail": "Página incompatível com a amostra limitada; revise os dados."}, status=422)
