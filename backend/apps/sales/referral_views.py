"""Indicação: a porta do lojista e a porta da cliente.

O motor está em referral.py. Aqui só entram as duas telas que o usam, e
nenhuma delas emite saldo: ligar a indicação e guardar um convite não
creditam ponto nenhum. Quem credita é a primeira compra da indicada.
"""
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.participants.models import ProgramParticipant
from apps.tenants.models import Tenant
from . import referral
from .models import Referral, ReferralProgram
from .views import safe_reply, staff_member

MAX_POINTS = 100_000
MAX_MINIMUM_CENTS = 100_000_00


# ---------- lojista ----------

def _allowed(request, tenant_id, writing=False):
    membership = staff_member(request.user, tenant_id)
    if membership is None:
        return None, safe_reply(
            {"detail": "Somente administradores podem configurar a indicação."}, 403)
    if writing and membership.tenant.status != Tenant.Status.ACTIVE:
        return None, safe_reply({"detail": "Esta loja não está ativa."}, 409)
    return membership, None


def _input(data):
    expected = {"active", "referrer_points", "friend_points", "minimum_purchase_cents"}
    if not isinstance(data, dict) or set(data) != expected:
        return None, "Informe se está ativa, os pontos de cada lado e a compra mínima."
    active = data["active"]
    if type(active) is not bool:
        return None, "Informe se está ativa, os pontos de cada lado e a compra mínima."
    for key, ceiling in (("referrer_points", MAX_POINTS), ("friend_points", MAX_POINTS),
                         ("minimum_purchase_cents", MAX_MINIMUM_CENTS)):
        value = data[key]
        if type(value) is not int or isinstance(value, bool) or not 0 <= value <= ceiling:
            return None, "Valor fora do permitido."
    # Ligar a indicação sem prêmio para ninguém é um botão que não faz nada.
    if active and data["referrer_points"] <= 0 and data["friend_points"] <= 0:
        return None, "Dê pontos a pelo menos um dos dois lados."
    return dict(active=active, referrer_points=data["referrer_points"],
                friend_points=data["friend_points"],
                minimum_purchase_cents=data["minimum_purchase_cents"]), None


def _merchant_payload(tenant_id):
    program = referral.program_of(tenant_id)
    made = Referral.objects.filter(tenant_id=tenant_id)
    return {
        "active": bool(program and program.active),
        "referrer_points": program.referrer_points if program else 200,
        "friend_points": program.friend_points if program else 200,
        "minimum_purchase_cents": program.minimum_purchase_cents if program else 5000,
        "settled": made.filter(status=Referral.Status.SETTLED).count(),
        "waiting": made.filter(status=Referral.Status.PENDING).count(),
        # Diz na tela o que o motor garante, para o lojista não precisar
        # descobrir pelo extrato.
        "pays_on_first_purchase": True,
        "grants_no_balance": True,
    }


class ReferralProgramView(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "put", "head", "options"]

    def get(self, request, tenant_id):
        _member, err = _allowed(request, tenant_id)
        if err is not None:
            return err
        return safe_reply(_merchant_payload(tenant_id))

    def put(self, request, tenant_id):
        membership, err = _allowed(request, tenant_id, writing=True)
        if err is not None:
            return err
        fields, problem = _input(request.data)
        if problem is not None:
            return safe_reply({"detail": problem}, 400)
        ReferralProgram.objects.update_or_create(
            tenant_id=tenant_id, defaults={**fields, "updated_by": request.user})
        return safe_reply(_merchant_payload(tenant_id))


# ---------- cliente ----------

class MemberReferralView(APIView):
    """O código da cliente, o que ela já ganhou e o que a amiga ganha."""

    permission_classes = [AllowAny]
    http_method_names = ["get", "options"]

    def get(self, request, slug):
        from apps.participants.member_portal_views import member_of_request
        tenant, participant = member_of_request(request, slug)
        if participant is None:
            return safe_reply({"detail": "Entre no clube para ver seu convite."}, 401)
        program = referral.program_of(tenant.pk)
        if program is None or not program.active:
            return safe_reply({"available": False})
        summary = referral.summary_for(participant)
        # Só quem ainda não comprou pode usar um convite: depois da primeira
        # compra ela é cliente da casa, e o campo some em vez de recusar. A
        # mesma pergunta que o register faz, pela mesma função: se a tela
        # oferecesse o campo e o register recusasse, seria pior que não ter.
        can_use = not Referral.objects.filter(
            tenant_id=tenant.pk, friend=participant).exists() and referral.is_new_customer(
            tenant.pk, participant)
        return safe_reply({
            "available": True,
            "code": referral.code_for(participant).code,
            "referrer_points": program.referrer_points,
            "friend_points": program.friend_points,
            "minimum_purchase_cents": program.minimum_purchase_cents,
            "invited": summary["invited"],
            "settled": summary["settled"],
            "points_earned": summary["points_earned"],
            "can_use_a_code": can_use,
        })


class MemberReferralUseView(APIView):
    """A cliente informa o código de quem a convidou. Não credita nada."""

    permission_classes = [AllowAny]
    http_method_names = ["post", "options"]

    def post(self, request, slug):
        from apps.participants.member_portal_views import member_of_request
        tenant, participant = member_of_request(request, slug)
        if participant is None:
            return safe_reply({"detail": "Entre no clube para usar um convite."}, 401)
        data = request.data
        if not isinstance(data, dict) or set(data) != {"code"}:
            return safe_reply({"detail": "Informe o código do convite."}, 400)
        code = data["code"]
        if not isinstance(code, str) or not 4 <= len(code.strip()) <= 16:
            return safe_reply({"detail": "Código do convite inválido."}, 400)
        created = referral.register(tenant_id=tenant.pk, code=code, friend=participant)
        if created is None:
            # Um motivo específico diria se um código existe, o que deixa
            # adivinhar códigos de verdade. A resposta é a mesma sempre.
            return safe_reply({"detail": "Não conseguimos usar esse convite."}, 409)
        program = referral.program_of(tenant.pk)
        return safe_reply({
            "accepted": True,
            "friend_points": program.friend_points,
            "minimum_purchase_cents": program.minimum_purchase_cents,
        })
