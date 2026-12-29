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

from apps.billing import mercadopago
from apps.billing.access import snapshot as billing_snapshot
from apps.billing.models import Plan, Subscription
from apps.billing.operations import BillingOperationError, set_subscription
from apps.billing.plan_operations import (EDITABLE as PLAN_FIELDS, PlanOperationError,
                                          create_plan, plan_row, rows as plan_rows,
                                          update_plan)
from apps.core.models import MerchantRegistration
from apps.core.registration_operations import (ACTIONS as REGISTRATION_ACTIONS,
                                               RegistrationOperationError)
from apps.core.registration_operations import apply as apply_registration
from apps.sales.operations import OperationError, set_operation_mode
from apps.sales.policy import COMMERCIAL, TEST
from apps.tenants.models import Tenant
from .backoffice import backoffice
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
    """O catálogo de planos: ler e criar.

    O GET serve dois públicos na mesma resposta: a tela de assinatura de uma
    loja, que só precisa de código e nome, e a tela de catálogo, que precisa
    saber se o plano está publicado no Mercado Pago e se o preço de lá ainda
    bate com o daqui.
    """
    permission_classes = [IsPlatformOperator]
    http_method_names = ["get", "post", "options"]

    def get(self, request):
        return Response({
            "plans": plan_rows(),
            "states": [{"value": s.value, "label": s.label} for s in Subscription.State],
            "providers": [{"value": p.value, "label": p.label} for p in Subscription.Provider],
            "mercadopago_configured": mercadopago.configured(),
        })

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - (set(PLAN_FIELDS) | {"code", "confirm"}):
            return Response({"detail": "Dados do plano inválidos."}, status=400)
        if data.get("confirm") != "CONFIRMO":
            return Response({"detail": "Para confirmar, digite CONFIRMO."}, status=400)
        changes = {k: v for k, v in data.items() if k in PLAN_FIELDS}
        try:
            plan = create_plan(request.user, code=data.get("code"), **changes)
        except PlanOperationError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response({"plan": plan_row(plan), "warnings": []}, status=201)


class OperatorPlanView(APIView):
    """Edita um plano. `code` não entra: é o identificador, não um rótulo."""
    permission_classes = [IsPlatformOperator]
    http_method_names = ["post", "options"]

    def post(self, request, code):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - (set(PLAN_FIELDS) | {"confirm"}):
            return Response({"detail": "Dados do plano inválidos."}, status=400)
        if data.get("confirm") != "CONFIRMO":
            return Response({"detail": "Para confirmar, digite CONFIRMO."}, status=400)
        plan = get_object_or_404(Plan, code=code)
        changes = {k: v for k, v in data.items() if k in PLAN_FIELDS}
        if not changes:
            return Response({"detail": "Nada para mudar."}, status=400)
        try:
            plan, warnings = update_plan(plan, request.user, **changes)
        except PlanOperationError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response({"plan": plan_row(plan), "warnings": warnings})


class OperatorPlanPublishView(APIView):
    """Publica (ou republica) o plano no Mercado Pago.

    Republicar é um pedido separado de propósito. Salvar um preço novo aqui não
    deve disparar cobrança nova lá sem alguém dizer que é isso mesmo.
    """
    permission_classes = [IsPlatformOperator]
    http_method_names = ["post", "options"]

    def post(self, request, code):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"confirm"}:
            return Response({"detail": "Dados inválidos."}, status=400)
        if data.get("confirm") != "PUBLICAR":
            return Response({"detail": "Para confirmar, digite PUBLICAR."}, status=400)
        if not mercadopago.configured():
            return Response(
                {"detail": "Cobrança por cartão não está configurada neste ambiente."},
                status=409)
        plan = get_object_or_404(Plan, code=code)
        if not plan.active:
            return Response({"detail": "Plano inativo não vai para o Mercado Pago."},
                            status=409)
        try:
            mercadopago.publish_plan(plan)
        except mercadopago.MercadoPagoError as exc:
            return Response({"detail": str(exc)}, status=409)
        plan.refresh_from_db()
        return Response({"plan": plan_row(plan)})


class OperatorBackofficeView(APIView):
    """A fila que antes só existia no /admin: privacidade, cadastros, divergências."""
    permission_classes = [IsPlatformOperator]
    http_method_names = ["get", "options"]

    def get(self, request):
        return Response(backoffice())


class OperatorRegistrationActionView(APIView):
    """Cancela, bloqueia ou restaura um cadastro de lojista.

    Excluir cadastro não mora aqui de propósito: é irreversível, e cancelar
    resolve o caso real. Continua só no Admin, onde é um caminho deliberado.
    """
    permission_classes = [IsPlatformOperator]
    http_method_names = ["post", "options"]

    def post(self, request, pk):
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"action", "confirm"}:
            return Response({"detail": "Dados inválidos."}, status=400)
        action = data.get("action")
        if action not in REGISTRATION_ACTIONS:
            return Response({"detail": "Ação desconhecida."}, status=400)
        if data.get("confirm") != "CONFIRMO":
            return Response({"detail": "Para confirmar, digite CONFIRMO."}, status=400)
        registration = get_object_or_404(MerchantRegistration, pk=pk)
        try:
            apply_registration(registration, action, request.user)
        except RegistrationOperationError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(backoffice())
