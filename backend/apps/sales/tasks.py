"""Tarefas do piloto de balcão: varredura horária e e-mail de aviso de saldo.

Sem token, destinatário ou valores em log. O worker confere de novo o consentimento
antes de enviar, porque ele pode ter sido retirado entre a fila e o envio.
"""
import logging
from datetime import datetime

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from apps.core.delivery_tracking import claim_delivery, finish_delivery, retry_or_fail
from apps.core.email_templates import transactional_message
from apps.core.models import EmailDispatch
from apps.participants.email_proof import email_delivery_ready
from apps.participants.models import ProgramParticipant

logger = logging.getLogger(__name__)


@shared_task(name="sales.pilot_wallet_scan", ignore_result=True)
def pilot_wallet_scan():
    from .notices import scan_all
    return scan_all()


@shared_task(name="sales.online_coupon_refresh", queue="nuvemshop", ignore_result=True)
def online_coupon_refresh():
    """Fila isolada com token OAuth: vence cupons, mantém o cupom de giftback em dia e
    devolve à fila os pedidos que o clube não conseguiu processar (tentativas esgotadas)."""
    from apps.nuvemshop.tasks import requeue_club_retries
    from .online import refresh_all
    out = refresh_all()
    requeue_club_retries()
    return out


def _money(cents):
    text = f"{cents / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return "R$ " + text


def notice_copy(*, store, gift, kind, amount, expires_at, min_order_cents=None, counter=True):
    """(assunto, título, texto, botão) do aviso — em reais no giftback, em pontos no modo pontos.

    counter=False (loja só no site): fala em usar no site, nunca em caixa.
    """
    when = expires_at.strftime("%d/%m")
    how = "É só dizer seu celular no caixa." if counter else "Use no site da loja com o cupom do seu Meu Clube."
    how_short = "é só dizer seu celular no caixa." if counter else "use no site com o cupom do seu Meu Clube."
    trade = "troque no caixa" if counter else "troque pelo seu Meu Clube e use no site"
    value = _money(amount) if gift else f"{amount:,}".replace(",", ".") + " pontos"
    if kind == "released":
        subject = (f"Seu crédito de {value} liberou | {store}" if gift else f"Seus {value} liberaram | {store}")
        title = "Seu crédito está liberado." if gift else "Seus pontos estão liberados."
        text = ((f"Você tem {value} de crédito para usar na próxima compra na {store}"
                 + (f", a partir de {_money(min_order_cents)}" if min_order_cents else "")
                 + f". {how} O crédito vale até {when}.") if gift else
                (f"Você tem {value} liberados no clube da {store}. Veja as recompensas e {trade}. "
                 f"Os pontos valem até {when}."))
    else:
        subject = (f"Seu crédito de {value} vence em breve | {store}" if gift
                   else f"Seus {value} vencem em breve | {store}")
        title = "Não deixe seu crédito vencer." if gift else "Não deixe seus pontos vencerem."
        text = ((f"Seu crédito de {value} na {store} vence em {when}. Use numa compra antes disso: "
                 + how_short) if gift else
                f"Seus {value} na {store} vencem em {when}. Troque por uma recompensa antes disso.")
    return subject, title, text, ("Ver meu crédito" if gift else "Ver meus pontos")


@shared_task(bind=True, max_retries=2, default_retry_delay=120, acks_late=True, ignore_result=True)
def send_credit_notice(self, participant_id: str, kind: str, amount: int, expires_iso: str, event_id=None):
    from .notices import recipient
    from .pilot import pilot_enabled, program_mode
    if not claim_delivery(event_id):
        return "duplicate"
    if not email_delivery_ready():
        finish_delivery(event_id, EmailDispatch.State.SKIPPED, "disabled")
        return "delivery_disabled"
    try:
        participant = ProgramParticipant.objects.select_related("tenant", "local_enrollment").get(pk=participant_id)
    except ProgramParticipant.DoesNotExist:
        finish_delivery(event_id, EmailDispatch.State.SKIPPED, "missing")
        return "not_found"
    try:
        email = recipient(participant)
        if not email or not pilot_enabled(participant.tenant_id) or kind not in ("released", "expiring"):
            finish_delivery(event_id, EmailDispatch.State.SKIPPED, "not_allowed")
            return "skipped"
        tenant = participant.tenant
        gift = program_mode(tenant.pk)
        from .policy import channels
        on_counter = channels(tenant)["counter"]
        subject, title, text, label = notice_copy(
            store=tenant.name, gift=bool(gift), kind=kind, amount=int(amount),
            expires_at=timezone.localtime(datetime.fromisoformat(expires_iso)),
            min_order_cents=gift.giftback_min_order_cents if gift else None, counter=on_counter)
        url = settings.FIDELIZA_PUBLIC_BASE_URL.rstrip("/") + "/clube/" + tenant.slug
        from .online import active_coupon
        coupon = active_coupon(participant)
        if coupon is not None and coupon.state == "issued":
            # Mesmo crédito, dois caminhos: cupom no site ou celular no caixa.
            text += f" No site, use o cupom {coupon.code} (já aplicado pelo botão abaixo)."
            if coupon.apply_url:
                url, label = coupon.apply_url, "Comprar com meu cupom"
        plain, html = transactional_message(
            title=title, greeting="Olá, " + participant.local_enrollment.name + "!",
            description=text, action_label=label, action_url=url,
            context="Clube " + tenant.name,
            safety_note=("A loja nunca pede senha ou código por e-mail. O saldo só é usado "
                         + ("no caixa ou pelo seu Meu Clube." if on_counter else "pelo seu Meu Clube e no site da loja.")),
            # Não é campanha: é o saldo da própria pessoa. Por isso o motivo é a
            # participação, e a saída é sair do clube, não desmarcar promoção.
            footer_note=("Você recebe este aviso porque participa do clube de " + tenant.name +
                         " e tem saldo em aberto. Para não receber mais, saia do clube em "
                         "Meu Clube → Perfil."),
        )
        message = EmailMultiAlternatives(subject=subject, body=plain, from_email=settings.DEFAULT_FROM_EMAIL, to=[email])
        message.attach_alternative(html, "text/html")
        message.send(fail_silently=False)
        finish_delivery(event_id, EmailDispatch.State.ACCEPTED)
        return "sent"
    except Exception as exc:
        retry_or_fail(self, event_id, exc)


@shared_task(name="sales.credit_since_join", queue="nuvemshop", ignore_result=True,
             bind=True, max_retries=6, default_retry_delay=300)
def credit_since_join_task(self, participant_id: str, after: str = ""):
    """Crédito retroativo desde a adesão (precisa do token OAuth: fila isolada)."""
    from apps.participants.models import ProgramParticipant
    from .online import credit_since_join
    participant = ProgramParticipant.objects.select_related("tenant").filter(pk=participant_id).first()
    if participant is None:
        return None
    try:
        out = credit_since_join(participant, after=after)
    except Exception:
        raise self.retry(exc=RuntimeError("credit_since_join_retry"),
                         countdown=300 * 2 ** self.request.retries) from None
    if out.get("retry_later"):              # Nuvemshop fora agora: tenta de novo (5, 10, 20… min), mesmo cursor
        raise self.retry(exc=RuntimeError("credit_since_join_search_unavailable"),
                         countdown=300 * 2 ** self.request.retries)
    if out.get("cursor"):                   # próximo lote começa depois do último tentado
        credit_since_join_task.apply_async(args=[participant_id, out["cursor"]], countdown=30)
    return out


@shared_task(name="sales.club_monthly_summary", ignore_result=True)
def club_monthly_summary():
    """Uma vez por mês: manda a cada loja com clube o que ele devolveu."""
    from .summary import scan_all
    return scan_all()


@shared_task(bind=True, name="sales.send_club_summary", max_retries=2,
             default_retry_delay=300, acks_late=True, ignore_result=True)
def send_club_summary(self, tenant_id: str, event_id=None):
    """Resumo mensal do lojista. Sem valores, loja ou destinatário em log."""
    from apps.tenants.models import Tenant
    from .pilot import pilot_enabled, program_mode
    from .results import club_results
    from .summary import PERIOD_DAYS, owners, summary_copy
    if not claim_delivery(event_id):
        return "duplicate"
    if not email_delivery_ready():
        finish_delivery(event_id, EmailDispatch.State.SKIPPED, "disabled")
        return "delivery_disabled"
    try:
        tenant = Tenant.objects.get(pk=tenant_id)
    except Tenant.DoesNotExist:
        finish_delivery(event_id, EmailDispatch.State.SKIPPED, "missing")
        return "not_found"
    try:
        # Confere de novo no worker: a loja pode ter pausado o clube depois da fila.
        if tenant.status != Tenant.Status.ACTIVE or not pilot_enabled(tenant.pk):
            finish_delivery(event_id, EmailDispatch.State.SKIPPED, "not_allowed")
            return "skipped"
        to = owners(tenant)
        data = club_results(tenant, days=PERIOD_DAYS)
        if not to or not data["purchases"]:
            finish_delivery(event_id, EmailDispatch.State.SKIPPED, "nothing_to_say")
            return "skipped"
        subject, title, text = summary_copy(
            store=tenant.name, gift=program_mode(tenant.pk), data=data)
        plain, html = transactional_message(
            title=title, greeting="Olá!", description=text,
            action_label="Ver os resultados no painel",
            action_url=settings.FIDELIZA_PUBLIC_BASE_URL.rstrip("/") + "/app/ferramentas/resultados",
            context="Resumo mensal do seu clube",
            safety_note=("São os números do seu painel, do mesmo período. Não dá para dizer "
                         "que o clube causou essas vendas: para isso seria preciso um grupo de "
                         "controle, que o piloto não tem."),
            footer_note=("Você recebe este resumo porque responde pela loja no Vidalys Fideliza. "
                         "Nenhum dado de cliente vai neste e-mail."),
        )
        message = EmailMultiAlternatives(subject=subject, body=plain,
                                         from_email=settings.DEFAULT_FROM_EMAIL, to=to)
        message.attach_alternative(html, "text/html")
        message.send(fail_silently=False)
        finish_delivery(event_id, EmailDispatch.State.ACCEPTED)
        logger.info("club_summary enviado tenant=%s destinatarios=%s", tenant.pk, len(to))
        return "sent"
    except Exception as exc:
        return retry_or_fail(self, event_id, exc)


@shared_task(name="points.expire_due_lots", ignore_result=True)
def expire_due_lots():
    """Escreve no ledger a expiração dos lotes vencidos.

    O saldo da cliente já ignorava lote vencido, então nada muda no número que
    ela vê. O que muda é o extrato dela passar a dizer por que o número caiu, e
    o relatório do lojista parar de marcar zero expirado para sempre.
    """
    from apps.points.expiry import expire_due
    return expire_due()
