"""O catálogo de planos: criar, editar, e saber se bate com o Mercado Pago.

Até aqui plano só nascia por migração de seed e só ia para o Mercado Pago por
linha de comando. Esta camada é o que o painel do operador chama, pelo mesmo
desenho do `operations.py` ao lado: a regra mora aqui, a view só traduz HTTP.

Três regras que não são óbvias e por isso estão escritas:

1. **`code` não muda depois de criado.** É por ele que `set_subscription`, os
   testes e qualquer integração encontram o plano. Renomear o código não
   renomeia um plano: órfã todas as referências a ele.

2. **Plano com assinatura viva não pode ser desativado.** Desativar some com
   ele da lista de escolha; se alguém ainda está nele, essa loja fica num
   plano que não existe mais na tela, e ninguém descobre até precisar mexer.

3. **Mudar preço aqui NÃO muda o que o Mercado Pago cobra.** Lá o preço vive
   no `preapproval_plan` publicado. Enquanto não republicar, o nosso número e
   a cobrança real discordam — e discordância silenciosa sobre dinheiro é o
   pior tipo. Por isso guardamos o preço publicado e mostramos a diferença.
"""
import logging

from django.db import transaction

from .models import Plan, Subscription

logger = logging.getLogger(__name__)

EDITABLE = ("name", "price_cents", "max_participants", "active")

# Para distinguir "não mandou o campo" de "mandou vazio, quer sem teto".
UNSET = object()


class PlanOperationError(Exception):
    """Motivo em português, para mostrar a quem pediu."""


def _check_actor(actor):
    if actor is None or not (actor.is_active and actor.is_superuser):
        raise PlanOperationError("Quem aprova precisa ser superusuário ativo.")


def _check_price(value):
    try:
        price = int(value)
    except (TypeError, ValueError) as exc:
        raise PlanOperationError("Preço inválido: informe em centavos.") from exc
    if price <= 0:
        raise PlanOperationError("Preço precisa ser maior que zero.")
    return price


def _check_ceiling(value):
    if value in (None, "", UNSET):
        return None
    try:
        ceiling = int(value)
    except (TypeError, ValueError) as exc:
        raise PlanOperationError("Teto de participantes inválido.") from exc
    if ceiling <= 0:
        raise PlanOperationError("Teto de participantes precisa ser maior que zero, "
                                 "ou vazio para sem teto.")
    return ceiling


def live_subscriptions(plan):
    """Assinaturas que ainda dependem deste plano. Cancelada não conta."""
    return (Subscription.objects.filter(plan=plan)
            .exclude(state=Subscription.State.CANCELED).count())


def plan_row(plan):
    """O plano como o painel precisa ver: inclui a discordância com o provedor."""
    published = bool(plan.mercadopago_plan_id)
    return {
        "code": plan.code,
        "name": plan.name,
        "price_cents": plan.price_cents,
        "max_participants": plan.max_participants,
        "active": plan.active,
        "published": published,
        # Publicado com outro preço = o Mercado Pago ainda cobra o antigo.
        "needs_republish": published and plan.mercadopago_price_cents != plan.price_cents,
        "published_price_cents": plan.mercadopago_price_cents if published else None,
        "live_subscriptions": live_subscriptions(plan),
    }


def rows():
    return [plan_row(p) for p in Plan.objects.order_by("price_cents")]


def planned_changes(plan, *, name=None, price_cents=None,
                    max_participants=UNSET, active=None):
    """O que mudaria, sem gravar nada, mais os avisos que o operador precisa ler."""
    fields, warnings = {}, []

    if name is not None:
        clean = str(name).strip()
        if not clean:
            raise PlanOperationError("Nome do plano não pode ficar vazio.")
        fields["name"] = clean[:80]

    if price_cents is not None:
        price = _check_price(price_cents)
        if plan is not None and price != plan.price_cents:
            fields["price_cents"] = price
            if plan.mercadopago_plan_id:
                warnings.append(
                    "O Mercado Pago continua cobrando o preço antigo até você "
                    "republicar este plano.")
            vivas = live_subscriptions(plan)
            if vivas:
                warnings.append(
                    f"{vivas} loja(s) estão neste plano. O preço novo só vale "
                    "para elas depois que a assinatura for recriada lá.")
        elif plan is None:
            fields["price_cents"] = price

    if max_participants is not UNSET:
        fields["max_participants"] = _check_ceiling(max_participants)

    if active is not None:
        want = bool(active)
        if plan is not None and not want and plan.active:
            vivas = live_subscriptions(plan)
            if vivas:
                raise PlanOperationError(
                    f"Não dá para desativar: {vivas} loja(s) ainda estão neste plano. "
                    "Mova essas lojas para outro plano antes.")
        fields["active"] = want

    return fields, warnings


@transaction.atomic
def create_plan(actor, *, code, **changes):
    _check_actor(actor)
    clean_code = str(code or "").strip().lower()
    if not clean_code:
        raise PlanOperationError("Informe o código do plano.")
    if Plan.objects.filter(code=clean_code).exists():
        raise PlanOperationError("Já existe um plano com esse código.")
    if changes.get("price_cents") is None:
        raise PlanOperationError("Informe o preço do plano.")
    if not str(changes.get("name") or "").strip():
        raise PlanOperationError("Informe o nome do plano.")

    fields, _ = planned_changes(None, **changes)
    plan = Plan.objects.create(code=clean_code, **fields)
    logger.warning("plan_created code=%s price=%s actor=%s",
                   plan.code, plan.price_cents, actor.pk)
    return plan


@transaction.atomic
def update_plan(plan, actor, **changes):
    _check_actor(actor)
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        # `code` cai aqui de propósito: ver a regra 1 no topo do arquivo.
        raise PlanOperationError(f"Campo não editável: {', '.join(sorted(unknown))}.")
    fields, warnings = planned_changes(plan, **changes)
    if not fields:
        raise PlanOperationError("Nada para mudar.")
    for key, value in fields.items():
        setattr(plan, key, value)
    plan.save(update_fields=list(fields))
    logger.warning("plan_updated code=%s campos=%s actor=%s",
                   plan.code, ",".join(sorted(fields)), actor.pk)
    return plan, warnings
