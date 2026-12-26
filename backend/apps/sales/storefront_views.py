"""Rotas públicas que a vitrine da loja consome.

São as duas únicas rotas do sistema que respondem para outro domínio, porque a
vitrine roda em bibelo.com.br e a API está em outro lugar. Por isso elas são
deliberadamente burras:

  - não leem sessão, não leem cookie e não aceitam credencial;
  - devolvem `Access-Control-Allow-Origin: *` SEM
    `Access-Control-Allow-Credentials`. A combinação perigosa é origem aberta
    COM credencial: aí qualquer site lê a resposta autenticada de quem está
    logado. Sem credencial, uma resposta que não tem nada de pessoal pode ser
    lida por qualquer um, porque é a mesma coisa que já está escrita na vitrine
    da loja;
  - não recebem e-mail, telefone, documento nem token de ninguém. Se um dia
    alguém quiser pôr saldo aqui, vai ter que mudar este arquivo inteiro, e é de
    propósito que seja difícil.

Limite de uso é por IP e por minuto: são rotas abertas, e aberta sem limite é
rota que alguém usa para medir a sua infraestrutura.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .storefront import MAX_AMOUNT_CENTS, earning_for, program

RATE_PER_MINUTE = 120


def _open(response, *, seconds=60):
    """Cabeçalhos de uma resposta pública e sem nada pessoal dentro."""
    response["Access-Control-Allow-Origin"] = "*"
    response["Access-Control-Allow-Methods"] = "GET, HEAD, OPTIONS"
    response["Access-Control-Max-Age"] = "600"
    # Sem Access-Control-Allow-Credentials. Ver o cabeçalho do módulo.
    response["Cache-Control"] = f"public, max-age={seconds}"
    response["Vary"] = "Origin"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _throttled(request):
    peer = request.META.get("REMOTE_ADDR", "")
    suffix = hashlib.sha256((settings.SECRET_KEY + peer).encode("utf-8")).hexdigest()[:28]
    key = f"fideliza:storefront:{suffix}"
    if cache.add(key, 1, timeout=60):
        return False
    try:
        return cache.incr(key) > RATE_PER_MINUTE
    except ValueError:
        return False


class StorefrontProgramView(APIView):
    """O clube desta loja, em regras públicas. Sem nada de ninguém."""
    permission_classes = [AllowAny]
    authentication_classes = []            # não lê sessão: ver o cabeçalho do módulo
    http_method_names = ["get", "head", "options"]

    def get(self, request, store_id):
        if _throttled(request):
            return _open(Response({"detail": "Muitas consultas. Tente mais tarde."}, status=429),
                         seconds=0)
        data = program(store_id)
        if data is None:
            return _open(Response({"detail": "Loja sem clube."}, status=404), seconds=0)
        return _open(Response(data))


class StorefrontEarningView(APIView):
    """Quanto este carrinho renderia, pela mesma conta que credita de verdade."""
    permission_classes = [AllowAny]
    authentication_classes = []
    http_method_names = ["get", "head", "options"]

    def get(self, request, store_id):
        if _throttled(request):
            return _open(Response({"detail": "Muitas consultas. Tente mais tarde."}, status=429),
                         seconds=0)
        raw = request.query_params.get("amount_cents", "")
        if (not raw.isascii() or not raw.isdecimal() or len(raw) > 9):
            return _open(Response({"detail": "Informe o total do carrinho em centavos."},
                                  status=400), seconds=0)
        amount = int(raw)
        if amount > MAX_AMOUNT_CENTS:
            return _open(Response({"detail": "Total do carrinho fora da faixa."}, status=400),
                         seconds=0)
        data = earning_for(store_id, amount)
        if data is None:
            return _open(Response({"detail": "Loja sem clube."}, status=404), seconds=0)
        # Resposta curta: a regra pode mudar no painel a qualquer momento.
        return _open(Response(data), seconds=30)


class StorefrontPromoView(APIView):
    """O convite da vitrine, visto e editado pelo lojista.

    Separado das rotas públicas de propósito: aqui exige sessão e papel, e as
    rotas públicas acima não leem sessão nenhuma. Misturar as duas coisas no
    mesmo arquivo já seria um convite a enganos; misturar na mesma rota seria
    um erro de segurança.
    """
    permission_classes = [IsAuthenticated]
    # Sem `authentication_classes` aqui: vale o padrão do projeto, com sessão.
    # As rotas públicas acima zeram essa lista de propósito; esta precisa dela.
    http_method_names = ["get", "put", "options"]

    def _member(self, request, tenant_id):
        from apps.tenants.models import TenantMembership
        return (TenantMembership.objects.filter(tenant_id=tenant_id, user=request.user)
                .select_related("tenant").first())

    def get(self, request, tenant_id):
        from .storefront import promo_payload
        member = self._member(request, tenant_id)
        if member is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        return Response({"promo": promo_payload(member.tenant),
                         "store_id": member.tenant.external_store_id})

    def put(self, request, tenant_id):
        from apps.tenants.models import TenantMembership
        from .storefront import promo_payload
        from .storefront_models import StorefrontPromo
        member = self._member(request, tenant_id)
        if member is None:
            return Response({"detail": "Loja não encontrada."}, status=404)
        if member.role not in (TenantMembership.Role.OWNER, TenantMembership.Role.ADMIN):
            return Response({"detail": "Só o dono ou um administrador muda a vitrine."}, status=403)

        data = request.data if isinstance(request.data, dict) else {}
        fields = {"enabled", "layout", "trigger", "delay_seconds", "headline", "body",
                  "cta", "accent", "frequency_days", "show_cart_value"}
        if set(data) - fields:
            return Response({"detail": "Dados do convite inválidos."}, status=400)

        promo = StorefrontPromo.objects.filter(tenant=member.tenant).first()
        if promo is None:
            promo = StorefrontPromo(tenant=member.tenant)
        for key, value in data.items():
            setattr(promo, key, value)
        promo.updated_by = request.user
        try:
            promo.full_clean(exclude=["tenant", "updated_by"])
        except Exception as exc:                      # ValidationError do Django
            detail = getattr(exc, "messages", None)
            return Response({"detail": detail[0] if detail else "Dados do convite inválidos."},
                            status=400)
        promo.save()
        return Response({"promo": promo_payload(member.tenant)})
