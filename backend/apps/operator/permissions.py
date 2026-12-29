"""Quem é operador da plataforma.

Este app lê TODAS as lojas, o que é exatamente o contrário da regra de
isolamento que vale no resto do sistema. Por isso o acesso é mais estreito que
em qualquer outra rota: superusuário ativo, e só.

Nenhum lojista chega aqui, nem o dono da loja, nem quem tem `TenantMembership`
de OWNER. Isolamento por `store_id` continua valendo em todo o resto.
"""
from rest_framework.permissions import BasePermission


class IsPlatformOperator(BasePermission):
    message = "Área restrita à equipe da plataforma."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.is_superuser)
