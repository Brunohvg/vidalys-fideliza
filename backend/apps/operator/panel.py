"""O que o operador precisa saber de cada loja, em uma tela só.

Hoje isso é descoberto rodando dez comandos por SSH no Coolify, uma loja de cada
vez. Com dez clientes isso não escala, e o que não escala deixa de ser feito: o
pedido travado na conferência fica travado, o webhook que parou fica parado.

Esta tela não é um relatório bonito, é uma lista de pendências. A pergunta que
ela responde é "em qual loja eu preciso mexer agora, e por quê".

Nada aqui inventa número. Toda contagem sai de uma consulta, e quando um dado
não existe o campo vem nulo em vez de zero: zero é uma afirmação, nulo não é.

Custo: as contagens pesadas (participantes, conferência, vendas, eventos) são
uma consulta cada para TODAS as lojas juntas. Mas assinatura, requisitos e
prontidão para comercial consultam por loja, porque cada uma depende do
regulamento, da regra e do estado da integração daquela loja. São cerca de dez
consultas por loja. Com dezenas de lojas isso é lento e aceitável; passando de
umas cem, esta função precisa de cache ou de uma coluna materializada. O teste
`test_cost_per_store_has_a_ceiling` existe para avisar se alguém piorar isso.
"""
from datetime import timedelta

from django.db.models import Count, Max, Min, Q
from django.utils import timezone

from apps.billing.access import over_plan_limit, snapshot as billing_snapshot
from apps.nuvemshop.models import NuvemshopInstallation, NuvemshopOrderRecheck
from apps.nuvemshop.order_webhook_models import OrderWebhookEvent
from apps.participants.models import ProgramParticipant
from apps.participants.signup_gate import signup_blockers
from apps.sales.models import CounterPilot, SaleRecord
from apps.sales.policy import COMMERCIAL, commercial_readiness, requirement_blockers
from apps.tenants.models import Tenant

# Uma conferência parada há mais de dois dias é uma cliente esperando crédito.
REVIEW_LATE = timedelta(days=2)
# Loja instalada que não recebe aviso de pedido há uma semana: ou não vendeu, ou
# o webhook caiu. As duas merecem um olhar, e o painel não sabe distinguir.
WEBHOOK_QUIET = timedelta(days=7)
# Reconsulta presa é pedido que não vira crédito.
RECHECK_STUCK = timedelta(hours=2)


def _attention(row, now):
    """As pendências desta loja, da mais urgente para a menos."""
    out = []
    if row["subscription"]["blockers"]:
        out.append({"level": "alto", "code": "assinatura", "text": row["subscription"]["blockers"][0]})
    if row["reviews"]["oldest_at"] and now - row["reviews"]["oldest_at"] > REVIEW_LATE:
        days = (now - row["reviews"]["oldest_at"]).days
        out.append({"level": "alto", "code": "conferencia_parada",
                    "text": f"{row['reviews']['pending']} venda(s) esperando conferência há {days} dia(s)."})
    if row["integration"]["stuck_rechecks"]:
        out.append({"level": "alto", "code": "reconsulta_presa",
                    "text": f"{row['integration']['stuck_rechecks']} pedido(s) com reconsulta presa."})
    if row["integration"]["connected"] and row["integration"]["last_event_at"] is None:
        out.append({"level": "medio", "code": "sem_evento",
                    "text": "Loja conectada que nunca recebeu aviso de pedido."})
    elif (row["integration"]["connected"] and row["integration"]["last_event_at"]
          and now - row["integration"]["last_event_at"] > WEBHOOK_QUIET):
        days = (now - row["integration"]["last_event_at"]).days
        out.append({"level": "medio", "code": "webhook_silencioso",
                    "text": f"Sem aviso de pedido há {days} dia(s)."})
    if row["club"]["active"] and row["club"]["blockers"]:
        out.append({"level": "alto", "code": "requisitos",
                    "text": "Loja em comercial com requisito faltando: " + row["club"]["blockers"][0]})
    elif row["club"]["active"] and not row["club"]["commercial"] and row["club"]["commercial_readiness"]:
        out.append({"level": "baixo", "code": "falta_para_comercial",
                    "text": "Para liberar o comercial falta: " + row["club"]["commercial_readiness"][0]})
    if row["signup"]["blockers"]:
        out.append({"level": "medio", "code": "cadastro_fechado",
                    "text": row["signup"]["blockers"][0]})
    if row["plan_limit"]:
        over = row["plan_limit"]
        out.append({"level": "baixo", "code": "acima_do_plano",
                    "text": (f"{over['active']} participantes ativos, {over['over']} acima do teto "
                             f"do plano. Não bloqueia nada: é conversa de upgrade.")})
    if not row["club"]["active"] and row["status"] == Tenant.Status.ACTIVE:
        out.append({"level": "baixo", "code": "clube_desligado",
                    "text": "Loja ativa que ainda não ligou o clube."})
    return out


def store_rows(now=None):
    """Uma linha por loja, com o que exige ação. Ver o custo no topo do módulo."""
    now = now or timezone.now()
    tenants = list(Tenant.objects.all().order_by("name"))
    if not tenants:
        return []
    ids = [t.pk for t in tenants]

    pilots = {p.tenant_id: p for p in
              CounterPilot.objects.filter(tenant_id__in=ids).select_related("tenant")}
    installs = {i.tenant_id: i for i in NuvemshopInstallation.objects.filter(tenant_id__in=ids)}

    participants = {r["tenant"]: r for r in ProgramParticipant.objects.filter(tenant_id__in=ids)
                    .values("tenant").annotate(
                        active=Count("pk", filter=Q(status=ProgramParticipant.Status.ACTIVE)),
                        total=Count("pk"))}
    reviews = {r["tenant"]: r for r in SaleRecord.objects.filter(
        tenant_id__in=ids, state=SaleRecord.State.AWAITING_REVIEW, removed_at__isnull=True)
        .values("tenant").annotate(pending=Count("pk"), oldest_at=Min("created_at"))}
    sales = {r["tenant"]: r for r in SaleRecord.objects.filter(tenant_id__in=ids)
             .values("tenant").annotate(last_at=Max("created_at"), total=Count("pk"))}
    events = {r["tenant"]: r for r in OrderWebhookEvent.objects.filter(tenant_id__in=ids)
              .values("tenant").annotate(last_at=Max("received_at"), total=Count("pk"))}
    stuck = {r["event__tenant"]: r["stuck"] for r in NuvemshopOrderRecheck.objects.filter(
        event__tenant_id__in=ids, status="pending", event__received_at__lt=now - RECHECK_STUCK)
        .values("event__tenant").annotate(stuck=Count("pk"))}

    rows = []
    for tenant in tenants:
        pilot = pilots.get(tenant.pk)
        row = {
            "slug": tenant.slug,
            "name": tenant.name,
            "platform": tenant.platform,
            "status": tenant.status,
            "status_label": Tenant.Status(tenant.status).label,
            "created_at": tenant.created_at,
            "club": {
                "configured": pilot is not None,
                "active": bool(pilot and pilot.active),
                "mode": pilot.operation_mode if pilot else None,
                "commercial": bool(pilot and pilot.operation_mode == COMMERCIAL),
                "counter_enabled": bool(pilot and pilot.counter_enabled),
                "online_earning": bool(pilot and pilot.online_earning),
                # O que falta agora, e o que faltaria para subir para comercial. A
                # cobrança NÃO entra aqui: ela já tem a sua própria linha.
                "blockers": requirement_blockers(pilot),
                "commercial_readiness": commercial_readiness(pilot),
            },
            "subscription": billing_snapshot(tenant, now=now),
            "plan_limit": over_plan_limit(tenant),
            "signup": {"blockers": signup_blockers(tenant)},
            "participants": {
                "active": participants.get(tenant.pk, {}).get("active", 0),
                "total": participants.get(tenant.pk, {}).get("total", 0),
            },
            "reviews": {
                "pending": reviews.get(tenant.pk, {}).get("pending", 0),
                "oldest_at": reviews.get(tenant.pk, {}).get("oldest_at"),
            },
            "sales": {
                "total": sales.get(tenant.pk, {}).get("total", 0),
                "last_at": sales.get(tenant.pk, {}).get("last_at"),
            },
            "integration": {
                "connected": tenant.pk in installs,
                "connected_at": installs[tenant.pk].connected_at if tenant.pk in installs else None,
                "store_id": installs[tenant.pk].store_id if tenant.pk in installs else None,
                "events": events.get(tenant.pk, {}).get("total", 0),
                "last_event_at": events.get(tenant.pk, {}).get("last_at"),
                "stuck_rechecks": stuck.get(tenant.pk, 0),
            },
        }
        row["attention"] = _attention(row, now)
        rows.append(row)
    return rows


LEVEL_ORDER = {"alto": 0, "medio": 1, "baixo": 2}


def overview(now=None):
    """A lista, mais a contagem que responde 'tem algo pegando?'."""
    now = now or timezone.now()
    rows = store_rows(now)
    rows.sort(key=lambda r: (LEVEL_ORDER.get(
        r["attention"][0]["level"], 9) if r["attention"] else 9, r["name"].lower()))
    high = sum(1 for r in rows if any(a["level"] == "alto" for a in r["attention"]))
    return {
        "generated_at": now,
        "stores": rows,
        "totals": {
            "stores": len(rows),
            "needs_attention": sum(1 for r in rows if r["attention"]),
            "high": high,
            "commercial": sum(1 for r in rows if r["club"]["commercial"]),
            "granting": sum(1 for r in rows if r["subscription"]["grants_allowed"]),
            "participants_active": sum(r["participants"]["active"] for r in rows),
            "reviews_pending": sum(r["reviews"]["pending"] for r in rows),
        },
    }
