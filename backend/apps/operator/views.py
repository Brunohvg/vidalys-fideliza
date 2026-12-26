"""Rotas do painel do operador. Só superusuário.

Leitura cobre todas as lojas. Escrita é estreita de propósito: duas ações, as
mesmas que hoje exigem SSH, cada uma com confirmação explícita no corpo do
pedido e registro em log. A regra de cada uma mora no app dono do assunto
(`sales.operations` e `billing.operations`), não aqui: esta camada só traduz
HTTP e nunca decide requisito.
"""
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.access import snapshot as billing_snapshot
from apps.billing.models import Plan, Subscription
from apps.billing.operations import BillingOperationError, set_subscription
from apps.sales.operations import OperationError, set_operation_mode
from apps.sales.policy import COMMERCIAL, TEST
from apps.tenants.models import Tenant
from .panel import overview, store_rows
from .permissions import IsPlatformOperator

SUBSCRIPTION_FIELDS = {"plan_code", "state", "provider", "trial_days", "paid_until", "note"}


class OperatorStoresView(APIView):
    """A lista de lojas com o que exige ação, ordenada pela urgência."""
    permission_classes = [IsPlatformOperator]
    http_method_names = ["get", "options"]

    def get(self, request):
        return Response(overview())


class OperatorStoreView(APIView):
    permission_classes = [IsPlatformOperator]
    http_method_names = ["get", "options"]

    def get(self, request, slug):
        get_object_or_404(Tenant, slug=slug)
        row = next((r for r in store_rows() if r["slug"] == slug), None)
        return Response(row) if row else Response({"detail": "Loja não encontrada."}, status=404)


class OperatorStoreOperationView(APIView):
    """Libera o modo comercial de uma loja, ou devolve para teste.

    A confirmação no corpo não é burocracia: comercial multiplica por quatro o
    teto por venda e por cinco o orçamento da loja. Quem clica tem que digitar
    para onde está indo.
    """
    permission_classes = [IsPlatformOperator]
    http_method_names = ["post", "options"]

    def post(self, request, slug):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"mode", "confirm"}:
            return Response({"detail": "Dados do modo de operação inválidos."}, status=400)
        mode = data.get("mode")
        if mode not in (TEST, COMMERCIAL):
            return Response({"detail": "Modo inválido: use test ou commercial."}, status=400)
        if data.get("confirm") != mode.upper():
            return Response({"detail": f"Para confirmar, digite {mode.upper()}."}, status=400)
        tenant = get_object_or_404(Tenant, slug=slug)
        try:
            result = set_operation_mode(tenant, mode, request.user)
        except OperationError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response({"store_slug": tenant.slug, **result})


class OperatorStoreSubscriptionView(APIView):
    """Registra plano e situação de assinatura. Não encosta em saldo de cliente."""
    permission_classes = [IsPlatformOperator]
    http_method_names = ["post", "options"]

    def post(self, request, slug):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - (SUBSCRIPTION_FIELDS | {"confirm"}):
            return Response({"detail": "Dados da assinatura inválidos."}, status=400)
        if data.get("confirm") != "CONFIRMO":
            return Response({"detail": "Para confirmar, digite CONFIRMO."}, status=400)
        tenant = get_object_or_404(Tenant, slug=slug)
        changes = {k: v for k, v in data.items() if k in SUBSCRIPTION_FIELDS and v not in (None, "")}
        if not changes:
            return Response({"detail": "Nada para mudar."}, status=400)
        try:
            set_subscription(tenant, request.user, **changes)
        except BillingOperationError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response({"store_slug": tenant.slug, "subscription": billing_snapshot(tenant)})


class OperatorPlansView(APIView):
    """Os planos que existem, para a tela montar a escolha sem chutar código."""
    permission_classes = [IsPlatformOperator]
    http_method_names = ["get", "options"]

    def get(self, request):
        return Response({
            "plans": [{"code": p.code, "name": p.name, "price_cents": p.price_cents,
                       "max_participants": p.max_participants, "active": p.active}
                      for p in Plan.objects.order_by("price_cents")],
            "states": [{"value": s.value, "label": s.label} for s in Subscription.State],
            "providers": [{"value": p.value, "label": p.label} for p in Subscription.Provider],
        })
