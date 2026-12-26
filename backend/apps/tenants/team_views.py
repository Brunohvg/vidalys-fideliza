"""Quem tem acesso a esta loja, e com que papel.

O modelo de papéis existe desde o começo (dono, administrador, analista) e nunca
teve tela: o dono criava a loja e ficava sozinho nela. Isso aparece no dia em
que o balcão liga e um vendedor precisa lançar venda, ou em que alguém sai da
empresa e o acesso continua de pé.

Três regras que valem a pena ler antes de mexer:

1. Uma loja NUNCA fica sem dono. Rebaixar ou remover o último dono é recusado.
2. Ninguém muda o próprio papel. Senão o dono vira analista sem querer e não
   tem como voltar, e um administrador se promoveria a dono sozinho.
3. Adicionar alguém exige que a pessoa JÁ tenha conta. Não há convite por
   e-mail aqui, e dizer isso em voz alta é melhor do que fingir que manda
   convite e deixar a pessoa esperando um e-mail que não vem.
"""
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import TenantMembership

ROLES = {TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN,
         TenantMembership.Role.ANALYST}
MANAGERS = (TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN)


def _display(membership):
    user = membership.user
    name = (user.get_full_name() or "").strip() or user.get_username()
    return {"id": str(membership.pk), "user_id": str(user.pk), "name": name,
            "email": user.email or user.get_username(), "role": membership.role,
            "role_label": TenantMembership.Role(membership.role).label,
            "since": membership.created_at.isoformat()}


def _owners(tenant_id):
    return TenantMembership.objects.filter(tenant_id=tenant_id,
                                           role=TenantMembership.Role.OWNER)


class TeamView(APIView):
    """A equipe da loja. Qualquer membro vê; só dono e administrador mexem."""
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "options"]

    def get(self, request, tenant_id):
        me = TenantMembership.objects.filter(tenant_id=tenant_id, user=request.user).first()
        if me is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        members = (TenantMembership.objects.filter(tenant_id=tenant_id)
                   .select_related("user").order_by("role", "created_at"))
        return Response({
            "members": [_display(m) for m in members],
            "my_membership_id": str(me.pk),
            "my_role": me.role,
            "can_manage": me.role in MANAGERS,
            # A tela precisa dizer a verdade: aqui não sai convite por e-mail.
            "invites_by_email": False,
        })

    @transaction.atomic
    def post(self, request, tenant_id):
        me = TenantMembership.objects.filter(tenant_id=tenant_id, user=request.user).first()
        if me is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        if me.role not in MANAGERS:
            return Response({"detail": "Só o dono ou um administrador muda a equipe."}, status=403)

        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"email", "role"}:
            return Response({"detail": "Dados do acesso inválidos."}, status=400)
        email = (data.get("email") or "").strip().casefold()
        role = data.get("role")
        if not email or role not in ROLES:
            return Response({"detail": "Informe o e-mail e um papel válido."}, status=400)

        User = get_user_model()
        user = (User.objects.filter(email__iexact=email).first()
                or User.objects.filter(username__iexact=email).first())
        if user is None:
            return Response({"detail": "Ninguém com esse e-mail tem conta ainda. "
                                       "Peça para a pessoa criar a conta e tente de novo."},
                            status=404)
        if TenantMembership.objects.filter(tenant_id=tenant_id, user=user).exists():
            return Response({"detail": "Essa pessoa já tem acesso a esta loja."}, status=409)

        membership = TenantMembership.objects.create(tenant_id=tenant_id, user=user, role=role)
        return Response({"member": _display(membership)}, status=201)


class TeamMemberView(APIView):
    """Mudar o papel de alguém, ou tirar o acesso."""
    permission_classes = [IsAuthenticated]
    http_method_names = ["patch", "delete", "options"]

    def _setup(self, request, tenant_id, membership_id):
        me = TenantMembership.objects.filter(tenant_id=tenant_id, user=request.user).first()
        if me is None:
            return None, Response({"detail": "Loja não encontrada."}, status=404)
        if me.role not in MANAGERS:
            return None, Response({"detail": "Só o dono ou um administrador muda a equipe."},
                                  status=403)
        target = (TenantMembership.objects.filter(tenant_id=tenant_id, pk=membership_id)
                  .select_related("user").first())
        if target is None:
            return None, Response({"detail": "Acesso não encontrado."}, status=404)
        if target.pk == me.pk:
            # Sem isto o dono se rebaixa sem querer e fica sem como voltar.
            return None, Response({"detail": "Você não muda o seu próprio acesso. "
                                             "Peça para outra pessoa da equipe."}, status=409)
        return target, None

    @transaction.atomic
    def patch(self, request, tenant_id, membership_id):
        target, error = self._setup(request, tenant_id, membership_id)
        if error:
            return error
        data = request.data if isinstance(request.data, dict) else {}
        if set(data) - {"role"} or data.get("role") not in ROLES:
            return Response({"detail": "Informe um papel válido."}, status=400)
        role = data["role"]
        if (target.role == TenantMembership.Role.OWNER and role != TenantMembership.Role.OWNER
                and _owners(tenant_id).count() <= 1):
            return Response({"detail": "A loja ficaria sem dono. Promova outra pessoa antes."},
                            status=409)
        target.role = role
        target.save(update_fields=["role"])
        return Response({"member": _display(target)})

    @transaction.atomic
    def delete(self, request, tenant_id, membership_id):
        target, error = self._setup(request, tenant_id, membership_id)
        if error:
            return error
        if target.role == TenantMembership.Role.OWNER and _owners(tenant_id).count() <= 1:
            return Response({"detail": "A loja ficaria sem dono. Promova outra pessoa antes."},
                            status=409)
        target.delete()
        return Response(status=204)
