"""Ficha da cliente no painel: o saldo dela por situação e as últimas movimentações.

Lê só o ledger (lotes vivos, mesmos números do Meu Clube). A única escrita é a liberação
da carência vencida (release_due), idempotente, igual à que o Meu Clube e o caixa já fazem.
Nada aqui concede, aprova ou estorna: a liberação é automática pelo prazo da regra.
"""
from django.db import transaction
from django.utils import timezone

from apps.points.models import PointEvent, PointWallet
from apps.points.services import balances_by_lot, lot_balances


def _source(lot):
    ref = lot.source_reference or ""
    if ref.startswith("site-refund:"):
        return "Devolução de cupom do site"
    if ref.startswith("counter-refund:"):
        return "Devolução de vale do caixa"
    if ref.startswith("site:"):
        return "Compra no site #" + ref.split(":", 1)[1]
    if ref.startswith("counter:"):
        return "Venda no balcão"
    return "Ajuste do clube"


LABEL = {
    PointEvent.Kind.ACCRUE: "{src}",
    PointEvent.Kind.RELEASE: "Liberado para usar · {src}",
    PointEvent.Kind.REDEEM: "Usado no caixa",
    PointEvent.Kind.REVERSE_PENDING: "Estornado antes de liberar · {src}",
    PointEvent.Kind.REVERSE_AVAILABLE: "Estornado · {src}",
    PointEvent.Kind.EXPIRE_PENDING: "Venceu na carência · {src}",
    PointEvent.Kind.EXPIRE_AVAILABLE: "Venceu sem uso · {src}",
}
SIGN = {PointEvent.Kind.ACCRUE: 1, PointEvent.Kind.RELEASE: 0, PointEvent.Kind.REDEEM: -1,
        PointEvent.Kind.REVERSE_PENDING: -1, PointEvent.Kind.REVERSE_AVAILABLE: -1,
        PointEvent.Kind.EXPIRE_PENDING: -1, PointEvent.Kind.EXPIRE_AVAILABLE: -1}


def wallet_summary(participant, *, recent=8):
    from apps.sales.pilot import _live_lots, release_due
    empty = {"available": 0, "pending": 0, "reserved": 0, "next_release": None, "next_expiry": None, "recent": []}
    wallet = PointWallet.objects.filter(participant=participant, tenant_id=participant.tenant_id).first()
    if wallet is None:
        return empty
    with transaction.atomic():
        release_due(wallet)
    totals = {"pending": 0, "available": 0, "reserved": 0}
    release, expiry = {}, {}
    # O extrato dela abre com um lote por compra na frente: uma query, não uma
    # por lote. O saldo vem em bloco e cada lote lê o seu.
    lotes = list(_live_lots(wallet))
    saldos = balances_by_lot(lotes)
    for lot in lotes:
        bal = saldos[lot.pk]
        for bucket, value in bal.items():
            totals[bucket] += value
        if bal["pending"] > 0:
            release.setdefault(lot.unlock_at, 0)
            release[lot.unlock_at] += bal["pending"]
        if bal["available"] > 0:
            expiry.setdefault(lot.expires_at, 0)
            expiry[lot.expires_at] += bal["available"]
    now = timezone.now()
    rows = []
    events = (PointEvent.objects.filter(lot__wallet=wallet).exclude(
        kind__in=(PointEvent.Kind.RESERVE, PointEvent.Kind.CANCEL_RESERVE))
        .select_related("lot").order_by("-created_at", "-id")[:recent])
    for event in events:
        src = _source(event.lot)
        label = LABEL.get(event.kind, "{src}").format(src=src)
        if event.external_receipt.startswith("site:") and event.kind in (
                PointEvent.Kind.REDEEM, PointEvent.Kind.REVERSE_AVAILABLE):
            label = "Cupom usado no site"
        status = ""
        if event.kind == PointEvent.Kind.ACCRUE:
            status = "Em carência" if lot_balances(event.lot)["pending"] > 0 and event.lot.unlock_at > now else ""
        rows.append({"id": str(event.pk), "kind": event.kind, "label": label, "status": status,
                     "delta": event.amount * SIGN.get(event.kind, 0), "amount": event.amount,
                     "at": event.created_at.isoformat()})
    first_release = min(release) if release else None
    first_expiry = min(expiry) if expiry else None
    return {
        **totals,
        "next_release": {"at": first_release.isoformat(), "amount": release[first_release]} if first_release else None,
        "next_expiry": {"at": first_expiry.isoformat(), "amount": expiry[first_expiry]} if first_expiry else None,
        "recent": rows,
    }
