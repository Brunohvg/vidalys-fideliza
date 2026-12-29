"""Faixas do nível VIP: cadastro pelo painel.

O motor de nível existia sem porta de entrada — nenhuma tela e nenhum
endpoint —, então nenhuma loja conseguia ligar o recurso. Isto é a porta.

Cadastrar faixa não emite saldo. O multiplicador só muda quantos pontos uma
venda futura gera, e sempre abaixo do teto por venda.
"""
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.tenants.models import Tenant
from .club_tiers import BASE_BPS, ladder, membership_counts
from .models import ClubTier
from .views import safe_reply, staff_member

MAX_TIERS = 6
MAX_SPEND_CENTS = 100_000_000
MAX_MULTIPLIER_BPS = 30_000


def _allowed(request, tenant_id, writing=False):
    membership = staff_member(request.user, tenant_id)
    if membership is None:
        return None, safe_reply({"detail": "Somente administradores podem gerenciar níveis."}, 403)
    if writing and membership.tenant.status != Tenant.Status.ACTIVE:
        return None, safe_reply({"detail": "Esta loja não está ativa."}, 409)
    return membership, None


def _input(data):
    """Valida o corpo. Devolve (campos, erro)."""
    expected = {"name", "minimum_spend_cents", "multiplier_bps"}
    if not isinstance(data, dict) or set(data) != expected:
        return None, "Informe nome, gasto mínimo e multiplicador."
    name = data["name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
        return None, "O nome do nível tem de 1 a 40 caracteres."
    spend, bps = data["minimum_spend_cents"], data["multiplier_bps"]
    if type(spend) is not int or isinstance(spend, bool) or not 0 <= spend <= MAX_SPEND_CENTS:
        return None, "Gasto mínimo inválido."
    if (type(bps) is not int or isinstance(bps, bool)
            or not BASE_BPS <= bps <= MAX_MULTIPLIER_BPS):
        return None, "O multiplicador vai de 1x a 3x."
    return {"name": name.strip(), "minimum_spend_cents": spend, "multiplier_bps": bps}, None


def _present(tier):
    return {"id": str(tier.id), "name": tier.name,
            "minimum_spend_cents": tier.minimum_spend_cents,
            "multiplier_bps": tier.multiplier_bps}


def _list_payload(tenant_id):
    data = ladder(tenant_id)
    # Quantas clientes caem em cada nível. Sem isto o lojista cria um nível de
    # R$ 5.000 sem saber que ninguém chega lá.
    counts = membership_counts(tenant_id)
    items = [
        {**tier, "members": counts["by_tier"].get(tier["id"], 0)}
        for tier in data["tiers"]
    ]
    return {
        "items": items,
        "max_tiers": MAX_TIERS,
        # Sem faixa de entrada em zero, quem gasta pouco fica sem nível: a
        # tela avisa em vez de deixar o lojista descobrir pelo silêncio.
        "has_entry_tier": bool(items) and items[0]["minimum_spend_cents"] == 0,
        "members_without_tier": counts["without_tier"],
        "active_members": counts["active"],
        "grants_no_balance": True,
    }


class ClubTiersView(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "head", "options"]

    def get(self, request, tenant_id):
        _member, err = _allowed(request, tenant_id)
        if err is not None:
            return err
        return safe_reply(_list_payload(tenant_id))

    @transaction.atomic
    def post(self, request, tenant_id):
        _member, err = _allowed(request, tenant_id, writing=True)
        if err is not None:
            return err
        fields, error = _input(request.data)
        if error:
            return safe_reply({"detail": error}, 400)
        if ClubTier.objects.filter(tenant_id=tenant_id).count() >= MAX_TIERS:
            return safe_reply({"detail": f"São no máximo {MAX_TIERS} níveis."}, 409)
        try:
            tier = ClubTier.objects.create(tenant_id=tenant_id, updated_by=request.user, **fields)
        except IntegrityError:
            transaction.set_rollback(True)
            return safe_reply({"detail": "Já existe um nível com esse gasto mínimo."}, 409)
        return safe_reply({"tier": _present(tier), **_list_payload(tenant_id)}, 201)


class ClubTierDetailView(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ["patch", "delete", "options"]

    @transaction.atomic
    def patch(self, request, tenant_id, tier_id):
        _member, err = _allowed(request, tenant_id, writing=True)
        if err is not None:
            return err
        fields, error = _input(request.data)
        if error:
            return safe_reply({"detail": error}, 400)
        tier = get_object_or_404(ClubTier.objects.select_for_update(),
                                 pk=tier_id, tenant_id=tenant_id)
        for key, value in fields.items():
            setattr(tier, key, value)
        tier.updated_by = request.user
        try:
            tier.save()
        except ValueError as exc:            # faixa congelada por concessão emitida
            transaction.set_rollback(True)
            return safe_reply({"detail": str(exc)}, 409)
        except IntegrityError:
            transaction.set_rollback(True)
            return safe_reply({"detail": "Já existe um nível com esse gasto mínimo."}, 409)
        return safe_reply({"tier": _present(tier), **_list_payload(tenant_id)})

    @transaction.atomic
    def delete(self, request, tenant_id, tier_id):
        _member, err = _allowed(request, tenant_id, writing=True)
        if err is not None:
            return err
        tier = get_object_or_404(ClubTier.objects.select_for_update(),
                                 pk=tier_id, tenant_id=tenant_id)
        try:
            tier.delete()
        except ValueError as exc:
            transaction.set_rollback(True)
            return safe_reply({"detail": str(exc)}, 409)
        return safe_reply({"deleted": True, "id": str(tier_id), **_list_payload(tenant_id)})
