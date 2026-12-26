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
            "payment": {"automatic": mercadopago.configured(),
                        "how": "card" if mercadopago.configured() else "pix_manual"},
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
                         "payment": {"automatic": False, "how": "pix_manual"}})
