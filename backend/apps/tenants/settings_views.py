"""Preferências reais por loja: leitura segura e edição versionada.

Nunca altera escopos OAuth, credenciais, saldo, termos jurídicos ou
publicação do programa. Nenhuma entrada controla HTML/CSS arbitrário.
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.access import snapshot as billing_snapshot
from apps.participants.signup_gate import public_signup_open, signup_blockers
from .branding_models import TenantBranding, TenantBrandingAudit
from .models import Tenant, TenantMembership


BRANDING_FIELDS = ("program_name", "primary_color", "accent_color", "support_email")
BRANDING_DEFAULTS = {
    "program_name": "",
    # Loja que nunca salvou a aparência usa as cores Vidalys, não o teal legado.
    "primary_color": "#6A3DF0",
    "accent_color": "#FFC857",
    "support_email": "",
}


def _snapshot(instance):
    if instance is None:
        return dict(BRANDING_DEFAULTS)
    return {field: getattr(instance, field) for field in BRANDING_FIELDS}


def _display(tenant, branding):
    data = _snapshot(branding)
    data["program_name"] = data["program_name"] or f"Clube {tenant.name[:74]}"
    return data


def _normalize(raw):
    if not isinstance(raw, dict) or set(raw) != set(BRANDING_FIELDS)|{"expected_version"}:
        raise ValueError("Envie apenas os campos da identidade e a versão esperada.")
    version = raw["expected_version"]
    if type(version) is not int or version < 0:
        raise ValueError("Versão de edição inválida.")
    values = {}
    for field in BRANDING_FIELDS:
        value = raw[field]
        if not isinstance(value, str) or any(ord(c)<32 for c in value):
            raise ValueError("Dados da identidade inválidos.")
        values[field] = value.strip()
    name = values["program_name"]
    if name and (len(name)<3 or len(name)>80):
        raise ValueError("O nome do programa deve ter entre 3 e 80 caracteres.")
    for color_field in ("primary_color", "accent_color"):
        color = values[color_field]
        if not re.fullmatch(r"#[A-Fa-f0-9]{6}", color):
            raise ValueError("Cores devem usar formato hexadecimal de 6 dígitos.")
        values[color_field] = color.upper()
    # O frontend usa texto preto ou branco conforme o contraste WCAG.
    # Não recusar uma cor que a própria prévia e o botão suportam.
    address=values["support_email"]
    if address:
        if len(address)>254:
            raise ValueError("E-mail de suporte muito longo.")
        try:
            validate_email(address)
        except ValidationError:
            raise ValueError("E-mail de suporte inválido.") from None
        values["support_email"] = address.casefold()
    return version, values


def _no_cache(response):
    response["Cache-Control"] = "private, no-store"
    return response


class TenantSettingsView(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "head", "options"]

    def get(self, request, tenant_id):
        member = get_object_or_404(
            TenantMembership.objects.select_related("tenant"),
            tenant_id=tenant_id, user=request.user
        )
        brand = TenantBranding.objects.filter(tenant_id=tenant_id).first()
        return _no_cache(Response({
            "tenant_id": str(tenant_id),
            "tenant_name": member.tenant.name,
            "tenant_slug": member.tenant.slug,
            "tenant_status": member.tenant.status,
            "can_edit": member.role in ("owner", "admin"),
            "version": brand.version if brand else 0,
            "branding": _display(member.tenant, brand),
            "public_link": None,
            "features": {
                "public_signup_enabled": public_signup_open(member.tenant),
                "signup_blockers": signup_blockers(member.tenant),
                "subscription": billing_snapshot(member.tenant),
                "email_delivery_enabled": settings.FIDELIZA_EMAIL_DELIVERY_ENABLED,
                "customer_preview_enabled": settings.FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED,
                "cashback_activation_enabled": False,
                "loyalty_live_enabled": member.tenant.loyalty_live_enabled,
                "loyalty_live_editable_from_panel": False,
                "custom_domain_available": False,
            },
            "note": "A identidade salva não ativa inscrições ou recompensas.",
        }))

    @transaction.atomic
    def patch(self, request, tenant_id):
        member = get_object_or_404(TenantMembership, tenant_id=tenant_id, user=request.user)
        if member.role not in ("owner", "admin"):
            return _no_cache(Response({"detail": "Somente administradores podem alterar a loja."},
                                      status=403))
        try:
            expected, values = _normalize(request.data)
        except ValueError as exc:
            return _no_cache(Response({"detail": str(exc)}, status=400))

        tenant=Tenant.objects.select_for_update().get(pk=tenant_id)
        current=TenantBranding.objects.select_for_update().filter(tenant=tenant).first()
        current_version = current.version if current else 0
        if expected != current_version:
            return _no_cache(Response({
                "detail": "As configurações mudaram. Atualize a página antes de salvar.",
                "current_version": current_version,
            }, status=409))
        before = _snapshot(current)
        if before == values:
            return _no_cache(Response({
                "version": current_version, "branding": _display(tenant, current),
                "updated": False,
            }))
        if current is None:
            current = TenantBranding.objects.create(
                tenant=tenant, version=1, updated_by=request.user, **values
            )
        else:
            for name,value in values.items():
                setattr(current,name,value)
            current.version += 1
            current.updated_by=request.user
            current.save(update_fields=list(BRANDING_FIELDS)+["version","updated_by","updated_at"])
        TenantBrandingAudit.objects.create(
            tenant=tenant, version=current.version, actor=request.user,
            before=before, after=_snapshot(current),
        )
        return _no_cache(Response({
            "version": current.version, "branding": _display(tenant, current),
            "updated": True,
        }))


class TenantAddressView(APIView):
    """Troca o endereço público do clube. O antigo continua funcionando."""
    permission_classes = [IsAuthenticated]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, tenant_id):
        from .club_address import address_taken, normalize_address
        from .models import TenantSlugAlias
        member = get_object_or_404(TenantMembership, tenant_id=tenant_id, user=request.user)
        if member.role not in ("owner", "admin"):
            return _no_cache(Response({"detail": "Somente administradores podem alterar a loja."},
                                      status=403))
        if not isinstance(request.data, dict) or set(request.data) != {"slug"}:
            return _no_cache(Response({"detail": "Envie apenas o novo endereço."}, status=400))
        try:
            value = normalize_address(request.data["slug"])
        except ValueError as exc:
            return _no_cache(Response({"detail": str(exc)}, status=400))
        tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
        if value == tenant.slug:
            return _no_cache(Response({"slug": tenant.slug, "updated": False}))
        if address_taken(value, tenant_id=tenant.pk):
            return _no_cache(Response({"detail": "Este endereço já está em uso. Escolha outro."},
                                      status=409))
        # Voltar a um endereço antigo da própria loja: ele deixa de ser apelido.
        TenantSlugAlias.objects.filter(slug=value, tenant=tenant).delete()
        TenantSlugAlias.objects.get_or_create(slug=tenant.slug, defaults={"tenant": tenant})
        tenant.slug = value
        tenant.save(update_fields=["slug", "updated_at"])
        return _no_cache(Response({"slug": tenant.slug, "updated": True}))
