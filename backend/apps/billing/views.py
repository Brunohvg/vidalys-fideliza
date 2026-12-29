"""Assinatura vista pelo lojista: o que existe, o que ele tem, e escolher um plano.

Esta camada NUNCA libera uma loja bloqueada. O lojista escolhe o plano que quer;
quem confirma pagamento é o provedor de cobrança ou o operador, nunca o próprio
assinante. Se isso fosse possível, uma loja em atraso se desbloquearia sozinha
trocando de plano, e a regra de cobrança inteira viraria enfeite.

Enquanto não existe adaptador de cobrança (Mercado Pago e fatura da Nuvemshop
vêm na 5b), a escolha vira assinatura com provedor `manual` e período de teste.
A tela diz isso em voz alta: cobrança é Pix conferido à mão.
"""
from django.db import transaction
from django.utils import timezone
from datetime import timedelta
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.models import TenantMembership

from . import mercadopago
from .access import over_plan_limit, snapshot
from .models import Plan, Subscription

TRIAL_DAYS = 14

# Cartão renova sozinho; Pix e boleto compram um mês. Essa diferença não é
# detalhe de implementação: é o que o lojista precisa ler antes de escolher.
METHODS = {
    "card": {"label": "Cartão", "renews": True,
             "note": "Renova sozinho todo mês. Dá para cancelar quando quiser."},
    "pix": {"label": "Pix", "renews": False,
            "note": "Paga um mês. No mês seguinte você paga de novo."},
    "boleto": {"label": "Boleto", "renews": False,
               "note": "Paga um mês, e compensa em até 3 dias úteis."},
}


def _payment_options(tenant):
    """O que a tela pode oferecer hoje, e a verdade sobre cada meio.

    Sem credencial completa no ambiente não há meio nenhum: oferecer botão que
    não cobra é pior que não ter botão, e a loja seguiria no Pix conferido à
    mão, que funciona.
    """
    if not mercadopago.configured():
        return {"automatic": False, "how": "pix_manual", "methods": []}
    return {"automatic": True, "how": "mercadopago",
            "methods": [{"id": key, **value} for key, value in METHODS.items()]}


def _member(request, tenant_id, *, editing=False):
    member = (TenantMembership.objects.filter(tenant_id=tenant_id, user=request.user)
              .select_related("tenant").first())
    if member is None:
        return None
    if editing and member.role not in (TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN):
        return False
    return member


def _plans():
    return [{"code": p.code, "name": p.name, "price_cents": p.price_cents,
             "max_participants": p.max_participants}
            for p in Plan.objects.filter(active=True).order_by("price_cents")]


class BillingPlansView(APIView):
    """Os planos e onde a loja está hoje."""
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "head", "options"]

    def get(self, request, tenant_id):
        member = _member(request, tenant_id)
        if not member:
            return Response({"detail": "Loja não encontrada."}, status=404)
        return Response({
            "plans": _plans(),
            "trial_days": TRIAL_DAYS,
            "subscription": snapshot(member.tenant),
            "over_plan_limit": over_plan_limit(member.tenant),
            # A tela precisa dizer a verdade sobre como se paga hoje. Cartão só
            # aparece quando há credencial no ambiente E o plano foi publicado
            # no Mercado Pago: oferecer botão que não cobra seria pior que não
            # ter botão.
            "payment": _payment_options(member.tenant),
        })


class BillingChooseView(APIView):
    """O lojista escolhe o plano. Isso NÃO paga e NÃO desbloqueia."""
    permission_classes = [IsAuthenticated]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, tenant_id):
        member = _member(request, tenant_id, editing=True)
        if member is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        if member is False:
            return Response({"detail": "Só o dono ou um administrador escolhe o plano."}, status=403)

        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"plan_code"}:
            return Response({"detail": "Dados do plano inválidos."}, status=400)
        plan = Plan.objects.filter(code=data.get("plan_code"), active=True).first()
        if plan is None:
            return Response({"detail": "Plano não encontrado."}, status=404)

        subscription = (Subscription.objects.select_for_update()
                        .filter(tenant=member.tenant).first())
        if subscription is None:
            Subscription.objects.create(
                tenant=member.tenant, plan=plan, provider=Subscription.Provider.MANUAL,
                state=Subscription.State.TRIALING,
                trial_ends_at=timezone.now() + timedelta(days=TRIAL_DAYS),
                note="Plano escolhido pelo lojista no painel.")
        else:
            # Troca de plano NUNCA mexe no estado. Loja em atraso que troca de
            # plano continua em atraso: quem reabre é pagamento, não escolha.
            subscription.plan = plan
            subscription.note = "Plano escolhido pelo lojista no painel."
            subscription.save(update_fields=["plan", "note", "updated_at"])

        return Response({"subscription": snapshot(member.tenant),
                         "payment": _payment_options(member.tenant)})


class BillingPayView(APIView):
    """O link para pagar. Não marca nada como pago: quem confirma é o webhook.

    Existia um vazio aqui que ninguém tinha notado: o link de assinatura já
    estava escrito em `mercadopago.subscribe_link`, mas nenhuma rota o
    devolvia. Na prática o lojista não conseguia pagar pelo painel por meio
    nenhum - a tela só dizia que a cobrança era Pix conferido à mão.
    """
    permission_classes = [IsAuthenticated]
    http_method_names = ["post", "options"]

    def post(self, request, tenant_id):
        member = _member(request, tenant_id, editing=True)
        if member is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        if member is False:
            return Response({"detail": "Só o dono ou um administrador paga a assinatura."},
                            status=403)
        if not mercadopago.configured():
            return Response({"detail": "A cobrança automática ainda não está ligada."},
                            status=409)

        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"plan_code", "method"}:
            return Response({"detail": "Dados do pagamento inválidos."}, status=400)
        method = str(data.get("method") or "")
        if method not in METHODS:
            return Response({"detail": "Escolha cartão, Pix ou boleto."}, status=400)

        subscription = Subscription.objects.filter(tenant=member.tenant).first()
        code = data.get("plan_code") or (subscription.plan.code if subscription else "")
        plan = Plan.objects.filter(code=code, active=True).first()
        if plan is None:
            return Response({"detail": "Escolha um plano antes de pagar."}, status=404)

        try:
            if method == "card":
                link = mercadopago.subscribe_link(plan)
            else:
                link = mercadopago.one_off_link(plan, method=method,
                                                tenant_id=member.tenant_id)
        except mercadopago.MercadoPagoError as erro:
            # A mensagem do módulo já é em português e não carrega dado do
            # pagador - foi escrita para ser mostrada.
            return Response({"detail": str(erro)}, status=502)
        return Response({"checkout_url": link, "method": method,
                         "renews": method == "card"})
