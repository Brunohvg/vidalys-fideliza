"""O que a vitrine da loja pode contar para quem está comprando.

Hoje a cliente só descobre o clube por e-mail ou entrando em /clube/<loja>. Na
vitrine, onde ela está decidindo a compra, não aparece nada. É o momento em que
o clube vale mais e é o único em que ele some.

O que este módulo expõe é só isto: as regras públicas do programa da loja e
quanto um carrinho de X reais renderia. Nada pessoal, nenhum saldo, nenhum
e-mail, nenhum identificador interno.

Por que não mostramos o saldo da cliente aqui: a vitrine roda no domínio da
loja, e dali ninguém consegue provar quem é a pessoa. E-mail digitado no
checkout não prova nada — qualquer um digita o e-mail de qualquer um. Um
endpoint público que aceitasse e-mail e devolvesse saldo seria um oráculo de
enumeração: daria para descobrir quem é do clube e quanto tem. Saldo continua só
no portal da cliente, atrás da verificação de e-mail dela.

A conta de quanto rende sai de `points_for`, a MESMA função que credita de
verdade. Se a vitrine tivesse a sua própria conta, um dia ela prometeria um
valor e o crédito chegaria outro, e a cliente teria razão em reclamar.
"""
from apps.tenants.models import Tenant

from .pilot import can_grant, mode_payload, points_for
from .storefront_models import DEFAULTS, StorefrontPromo
from .policy import can_operate

# Carrinho acima disto é erro de quem chamou, não compra.
MAX_AMOUNT_CENTS = 100_000_000


def _tenant_by_store(store_id):
    """A loja Nuvemshop com este id de loja, se ela existe e está ativa."""
    if not isinstance(store_id, str) or not 1 <= len(store_id) <= 64 or not store_id.isdecimal():
        return None
    return Tenant.objects.filter(external_store_id=store_id, platform="nuvemshop",
                                 status=Tenant.Status.ACTIVE).first()


def program(store_id):
    """Resumo público do clube desta loja, ou None quando não há nada a mostrar.

    `earning_open` diz se a loja PODE conceder crédito novo agora. Quando é
    falso a vitrine não promete nada: ela só leva ao clube, porque quem já é do
    clube continua podendo consultar e usar o que ganhou. Prometer cashback de
    uma loja que não pode conceder seria mentir na cara da cliente.
    """
    tenant = _tenant_by_store(store_id)
    if tenant is None:
        return None
    mode = mode_payload(tenant.pk)
    earning = bool(can_grant(tenant) and can_operate(tenant, "site_earn"))
    payload = {
        "store_name": tenant.name,
        "store_slug": tenant.slug,
        "club_url": f"/clube/{tenant.slug}",
        "earning_open": earning,
        "mode": mode["mode"],
    }
    payload["promo"] = promo_payload(tenant)
    if mode["mode"] == "giftback":
        payload["giftback"] = {
            # Ganhar não tem pedido mínimo. O mínimo é para GASTAR: ele vira o
            # valor mínimo do cupom. Trocar os dois de lugar seria mentira na
            # tela de quem está comprando.
            "percent_bps": mode["percent_bps"],
            "cap_cents": mode["cap_cents"],
            "spend_min_order_cents": mode["min_order_cents"],
            "validity_days": mode["validity_days"],
            "hold_days": mode["hold_days"],
        }
    return payload


def earning_for(store_id, amount_cents):
    """Quanto este carrinho renderia, pela mesma função que credita de verdade.

    Devolve None quando a loja não existe. `earns` vem zerado, e não omitido,
    quando a loja não pode conceder: a vitrine precisa saber a diferença entre
    "não rende nada" e "não consegui perguntar".
    """
    tenant = _tenant_by_store(store_id)
    if tenant is None:
        return None
    if not isinstance(amount_cents, int) or not 0 <= amount_cents <= MAX_AMOUNT_CENTS:
        return None
    mode = mode_payload(tenant.pk)
    unit = "cents" if mode["mode"] == "giftback" else "points"
    if not (can_grant(tenant) and can_operate(tenant, "site_earn")):
        return {"amount_cents": amount_cents, "earns": 0, "at_store_cap": False,
                "unit": unit, "earning_open": False}
    earns, _pilot_ceiling = points_for(tenant.pk, amount_cents)
    return {
        "amount_cents": amount_cents,
        "earns": earns,
        # O SEGUNDO valor de `points_for` NÃO serve aqui: ele diz que o teto
        # interno do piloto cortou o valor, que é mecanismo de contenção nosso,
        # não o teto que a loja anuncia. Um teste pegou isso: numa compra de
        # R$ 10.000 o crédito sai no teto de R$ 20 da loja e aquele sinal vem
        # falso, porque quem cortou foi o teto do giftback, não o do piloto.
        # O que interessa para quem está comprando é só isto: o valor chegou no
        # máximo que esta loja dá por compra. Sem fórmula repetida: se o crédito
        # é igual ao teto anunciado, está no teto.
        "at_store_cap": bool(mode["mode"] == "giftback" and earns == mode["cap_cents"]),
        # Em pontos o número NÃO é dinheiro: a vitrine não pode escrever R$.
        "unit": unit,
        "earning_open": True,
    }


def promo_payload(tenant):
    """O convite que o lojista configurou, ou o padrão desligado.

    Desligado devolve `enabled: False` em vez de sumir: a vitrine precisa saber
    a diferença entre "o lojista não quer" e "não consegui perguntar".

    Texto vazio não é erro — o renderizador usa a frase padrão dele, montada a
    partir da regra real da loja. Assim o lojista liga sem escrever nada e o
    convite já diz a porcentagem certa.
    """
    promo = StorefrontPromo.objects.filter(tenant=tenant).first()
    if promo is None:
        return dict(DEFAULTS)
    return {
        "enabled": promo.enabled,
        "layout": promo.layout,
        "trigger": promo.trigger,
        "delay_seconds": promo.delay_seconds,
        "headline": promo.headline,
        "body": promo.body,
        "cta": promo.cta,
        "accent": promo.accent,
        "frequency_days": promo.frequency_days,
        "show_cart_value": promo.show_cart_value,
    }
