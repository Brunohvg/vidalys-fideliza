"""Portal do consumidor: apenas dados de sua adesão e nenhum saldo inventado.

Um link HMAC de uso único autentica uma submissão com e-mail comprovado.
Não usa login do lojista nem permite escolher participant_id na requisição.
"""
import hashlib
import hmac
import re
import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.delivery_tracking import enqueue_email
from apps.sales.campaign_engine import offers_for
from apps.sales.models import DiscountRewardDraft, PointRuleDraft
from apps.points.models import PointWallet, PointLot, PointEntry, PointEvent
from apps.loyalty.models import LoyaltyEngagement
from apps.wallets.models import CashbackWallet, CashbackEntry
from apps.core.models import EmailDispatch
from apps.tenants.club_address import canonical_slug
from apps.tenants.branding_models import TenantBranding
from apps.tenants.models import Tenant
from apps.tenants.settings_views import _display
from .email_proof import digest, email_links_enabled, make_code, make_token
from .signup_gate import public_signup_open
from .enrollment_models import (
    EnrollmentSubmission, MemberAccessChallenge, ProgramTerms,
)
from .enrollment_views import _limit_public, secure, terms_payload, valid_object
from .models import ProgramParticipant

LINK_TTL = timedelta(minutes=15)
SESSION_TTL = timedelta(hours=12)
# "Manter conectado neste aparelho": o cliente entra uma vez e o app instalado continua aberto.
REMEMBER_TTL = timedelta(days=180)
CODE_ATTEMPTS = 5
SESSION_SUBMISSION = "fideliza_member_submission_id"
SESSION_TENANT = "fideliza_member_tenant_id"
SESSION_EXPIRES = "fideliza_member_expires_ts"
PERMITTED = (
    EnrollmentSubmission.Status.EMAIL_VERIFIED,
    EnrollmentSubmission.Status.LINKED,
    EnrollmentSubmission.Status.MEMBER,
)


def _tenant(slug):
    return get_object_or_404(Tenant, slug=canonical_slug(slug), status=Tenant.Status.ACTIVE)


def _generic():
    # Nunca revelar se o e-mail foi inscrito ou se já está vinculado.
    return secure(Response({
        "status": "accepted",
        "message": "Se houver adesão com e-mail confirmado, enviaremos um link privado.",
    }, status=202))


def _is_verified(submission, tenant_id):
    return bool(
        submission and submission.tenant_id == tenant_id
        and submission.email_verified_at is not None
        and submission.withdrawn_at is None
        and submission.status in PERMITTED
    )


def _participant(submission):
    # Cadastro local futuro e vínculos legados da Nuvemshop chegam à mesma tela.
    local = getattr(submission, "participant", None)
    if local is not None:
        return local
    link = getattr(submission, "customer_link", None)
    return link.participant if link else None


# Reserva e cancelamento de reserva NÃO entram no extrato da cliente: são
# contabilidade interna do cupom, não mudam o que ela tem, e apareciam como
# "Pontos reservados — 0" seguido de "Reserva cancelada — 0". Para quem lê,
# isso é ruído com cara de erro. A reserva viva ela já vê em Trocar, como o
# cupom que está segurando o saldo.
INTERNAL_KINDS = (PointEvent.Kind.RESERVE, PointEvent.Kind.CANCEL_RESERVE)

POINT_HISTORY = {
    PointEvent.Kind.ACCRUE: ("Compra registrada", 1),
    PointEvent.Kind.RELEASE: ("Pontos liberados da carência", 0),
    PointEvent.Kind.REDEEM: ("Vale usado na loja", -1),
    PointEvent.Kind.REVERSE_PENDING: ("Compra estornada antes da liberação", -1),
    PointEvent.Kind.REVERSE_AVAILABLE: ("Compra estornada após liberação", -1),
    PointEvent.Kind.EXPIRE_PENDING: ("Pontos expirados em carência", -1),
    PointEvent.Kind.EXPIRE_AVAILABLE: ("Pontos expirados", -1),
}
# Mesmo ledger no modo giftback (1 unidade = R$ 0,01), com palavras de crédito.
GIFT_HISTORY = {
    PointEvent.Kind.ACCRUE: ("Crédito da compra", 1),
    PointEvent.Kind.RELEASE: ("Crédito liberado para usar", 0),
    PointEvent.Kind.REDEEM: ("Crédito usado na loja", -1),
    PointEvent.Kind.REVERSE_PENDING: ("Compra estornada antes da liberação", -1),
    PointEvent.Kind.REVERSE_AVAILABLE: ("Compra estornada após liberação", -1),
    PointEvent.Kind.EXPIRE_PENDING: ("Crédito vencido", -1),
    PointEvent.Kind.EXPIRE_AVAILABLE: ("Crédito vencido", -1),
}


def _ledger_snapshot(tenant, participant):
    """Extrato interno, sem tratar pontos como liquidáveis/resgatáveis.

    Não inclui saldos de lotes expirados mesmo que a rotina de expiração
    ainda não tenha gravado o lançamento. Nenhuma escrita é realizada.
    """
    if not participant or participant.status != ProgramParticipant.Status.ACTIVE:
        return None
    wallet = PointWallet.objects.filter(tenant=tenant, participant=participant).first()
    if wallet is None:
        return None
    now = timezone.now()
    entries = PointEntry.objects.filter(
        event__lot__wallet=wallet, event__lot__tenant=tenant,
        event__lot__expires_at__gt=now,
    )
    totals = dict(entries.values_list("bucket").annotate(total=Sum("delta")))
    pending = totals.get("pending", 0) or 0
    available = totals.get("available", 0) or 0
    reserved = totals.get("reserved", 0) or 0
    if any(type(value) is not int or value < 0 for value in (pending, available, reserved)):
        # Nunca exibir saldo negativo ou inconsistência como pontos utilizáveis.
        return None
    soon = (entries.filter(bucket="available",
             event__lot__expires_at__lte=now + timedelta(days=30))
            .aggregate(total=Sum("delta"))["total"] or 0)
    if soon < 0:
        return None
    from apps.sales.pilot import RESTORE_RULE, program_mode
    gift = bool(program_mode(tenant.pk))
    labels = GIFT_HISTORY if gift else POINT_HISTORY
    history = []
    for event in (PointEvent.objects.filter(
        lot__wallet=wallet, lot__tenant=tenant,
    ).exclude(kind__in=INTERNAL_KINDS)
     .select_related("lot").order_by("-created_at", "-id")[:20]):
        desc, sign = labels.get(event.kind, ("Movimentação interna", 0))
        if event.kind == PointEvent.Kind.ACCRUE and event.lot.rule_version == RESTORE_RULE:
            desc = ("Crédito" if gift else "Pontos") + " de volta: pedido cancelado"
        elif event.kind == PointEvent.Kind.REVERSE_AVAILABLE and event.external_receipt.startswith("site:"):
            desc = "Cupom usado no site"
        history.append({
            "id":str(event.pk),"kind":event.kind,
            "points_delta":event.amount * sign,
            "created_at":event.created_at.isoformat(),
            "description":desc,
        })
    return {
        "points_balance":available,
        "points_pending":pending,
        "points_expiring":soon,
        "points_status":"ledger_only",
        "transactions":history,
    }




def _member_vip_snapshot(tenant, participant):
    """Nível a partir das faixas da loja e do gasto real em vendas que contam.

    Antes somava LoyaltyGrant, que o caminho em produção nunca grava: o Meu
    Clube mostrava nível vazio enquanto o balcão já aplicava multiplicador na
    mesma cliente. Agora os dois leem a mesma definição e o mesmo histórico.
    """
    empty = {"vip_level": None, "vip_next_level": None, "vip_progress_percent": None,
             "vip_multiplier_bps": None}
    if not participant:
        return empty
    from apps.sales.club_tiers import ladder
    data = ladder(tenant.pk, participant.pk)
    tiers = data["tiers"]
    if not tiers:
        return empty
    spent = data["spent_cents"]
    # Exigíamos faixa de entrada em zero para mostrar qualquer coisa. Com uma
    # loja que criou só "Ouro a partir de R$ 500", o balcão já dava 1,5x a quem
    # passou dos R$ 500 e o Meu Clube não contava nada — nem para quem já era
    # Ouro. O nível que a cliente TEM não depende de existir degrau em zero;
    # só a barra de progresso precisa de uma base, e sem faixa de entrada a
    # base é o zero natural.
    reached = [i for i, tier in enumerate(tiers) if tier["minimum_spend_cents"] <= spent]
    current = tiers[max(reached)] if reached else None
    following = max(reached) + 1 if reached else 0
    next_tier = tiers[following] if following < len(tiers) else None
    base = current["minimum_spend_cents"] if current else 0
    if next_tier:
        gap = next_tier["minimum_spend_cents"] - base
        percent = min(100, max(0, (spent - base) * 100 // gap)) if gap > 0 else 100
    else:
        percent = 100
    return {
        "vip_level": current["name"] if current else None,
        "vip_next_level": next_tier["name"] if next_tier else None,
        "vip_progress_percent": percent,
        # Sem isto a tela de Regras diz "ganhe 2%" para quem ganha 3%: o nível
        # multiplica a taxa e a cliente não tinha como saber a dela.
        "vip_multiplier_bps": current["multiplier_bps"] if current else None,
    }


def _member_cashback_snapshot(tenant, participant):
    """Saldo do ledger, não disponibilidade de pagamento ou checkout."""
    empty = {
        "cashback_balance_cents": None,
        "cashback_pending_cents": None,
        "cashback_status": "not_active",
    }
    if not participant:
        return empty
    wallet = CashbackWallet.objects.filter(tenant=tenant, participant=participant).first()
    if wallet is None:
        return empty
    balances = dict(CashbackEntry.objects.filter(event__wallet=wallet).values_list(
        "bucket",
    ).annotate(total=Sum("delta_cents")))
    available = balances.get("available", 0) or 0
    pending = balances.get("pending", 0) or 0
    if type(available) is not int or type(pending) is not int or available < 0 or pending < 0:
        return empty
    return {
        "cashback_balance_cents": available,
        "cashback_pending_cents": pending,
        "cashback_status": "ledger_only",
    }


def _member_missions(tenant, participant):
    """Candidaturas verificadas; não gera nem afirma benefício concedido."""
    if not participant:
        return []
    titles = {
        LoyaltyEngagement.Kind.PROFILE: "Perfil confirmado",
        LoyaltyEngagement.Kind.BIRTHDAY: "Aniversário verificado",
        LoyaltyEngagement.Kind.WINBACK: "Retorno ao clube",
    }
    return [
        {"id": str(item.pk), "title": titles[item.kind], "state": "eligible"}
        for item in LoyaltyEngagement.objects.filter(
            tenant=tenant, participant=participant,
        ).order_by("-created_at")[:6]
    ]


def _site(tenant, participant):
    """Cupons do clube no site: se a loja liberou e quais cupons a cliente tem agora."""
    from apps.sales.models import OnlineCoupon
    from apps.sales.online import ACTIVE, coupons_live, present_coupon
    coupons = OnlineCoupon.objects.filter(participant=participant, state__in=ACTIVE).select_related("reward")
    return {"coupons_enabled": coupons_live(tenant),
            "coupons": [present_coupon(c) for c in coupons.order_by("-created_at")[:5]]}


def _program(tenant):
    from apps.sales.pilot import mode_payload
    return mode_payload(tenant.pk)


def _channels(tenant):
    from apps.sales.policy import channels
    return channels(tenant)


def _counter_pilot(tenant):
    from apps.sales.pilot import pilot_enabled
    return pilot_enabled(tenant)


def _pilot_redemption_ready(tenant):
    # A flag local NÃO basta: exigimos gates financeiros + comprovante PSP
    # e autorização de cupons do mesmo OAuth/tenant.
    if not (tenant.status == Tenant.Status.ACTIVE
            and tenant.platform == "nuvemshop"
            and tenant.loyalty_live_enabled
            and settings.FIDELIZA_POINTS_WRITES_ENABLED
            and settings.FIDELIZA_LEDGER_WRITES_ENABLED
            and settings.FIDELIZA_LOYALTY_FINANCIAL_EXECUTION_ENABLED
            and settings.FIDELIZA_TRUSTED_PAYMENT_ADAPTERS
            and settings.FIDELIZA_NUVEMSHOP_COUPON_OUTBOUND_ENABLED
            and settings.FIDELIZA_NUVEMSHOP_ORDERS_PREVIEW_ENABLED
            and settings.FIDELIZA_NUVEMSHOP_ORDER_WEBHOOKS_ENABLED
            and settings.FIDELIZA_NUVEMSHOP_ORDER_RECHECK_ENABLED):
        return False
    from apps.nuvemshop.models import NuvemshopInstallation
    from apps.nuvemshop.scopes import parse_scopes
    return NuvemshopInstallation.objects.filter(
        tenant=tenant, store_id=tenant.external_store_id,
    ).filter(scope__contains="write_coupons").exists()


def _published_catalog(tenant, *, points_balance=None, live=False):
    """Somente ofertas marcadas como publicadas no próprio tenant.

    A mesma lista alimenta visitante e participante. Não contém dados do
    cliente, saldos, cupons nem promessa de resgate ativo.
    """
    return [
        {
            "id":str(item.id), "title":item.title,
            "points_cost":item.points_cost, "discount_cents":item.discount_cents,
            "min_order_cents":item.min_order_cents,
            "redemption_unit":item.redemption_unit,
            "status": "available" if (
                live and points_balance is not None and
                item.redemption_unit == "points" and
                points_balance >= item.points_cost and
                "nuvemshop" in item.allowed_channels.split(",") and
                (item.expires_at is None or item.expires_at > timezone.now()) and
                (item.valid_from is None or item.valid_from <= timezone.now())
            ) else "locked",
            "points_missing": (
                max(0, item.points_cost - points_balance)
                if live and points_balance is not None else None
            ),
            "redemption_enabled": bool(
                live and points_balance is not None and
                item.redemption_unit == "points" and
                points_balance >= item.points_cost and
                "nuvemshop" in item.allowed_channels.split(",") and
                (item.expires_at is None or item.expires_at > timezone.now()) and
                (item.valid_from is None or item.valid_from <= timezone.now())
            ),
        }
        for item in DiscountRewardDraft.objects.filter(
            tenant=tenant,
            publication_status=DiscountRewardDraft.PublicationStatus.PUBLISHED,
        ).order_by("points_cost","created_at","id")[:30]
    ]


def _earning_rule(tenant):
    """Regra divulgada pela loja (a mesma da tela "Como ganhar"). Não concede pontos."""
    rule = PointRuleDraft.objects.filter(tenant=tenant).first()
    if not rule or not rule.points or not rule.per_cents:
        return None
    return {
        "points": rule.points, "per_cents": rule.per_cents,
        "hold_days": rule.hold_days, "validity_days": rule.validity_days,
    }


class MemberClubPublicView(APIView):
    permission_classes = [AllowAny]
    http_method_names = ["get", "head", "options"]

    def get(self, request, slug):
        tenant = _tenant(slug)
        terms = ProgramTerms.objects.filter(tenant=tenant, active=True).first()
        brand = TenantBranding.objects.filter(tenant=tenant).first()
        live = _pilot_redemption_ready(tenant)
        return secure(Response({
            "store_name": tenant.name,
            "store_slug": tenant.slug,
            "branding": _display(tenant, brand),
            "terms": terms_payload(terms) if terms else None,
            "signup_available": public_signup_open(tenant, terms=terms),
            "points_enabled": live or _counter_pilot(tenant),
            "channels": _channels(tenant),
            "rewards_enabled": live,
            "redemption_enabled": live,
            "published_rewards": _published_catalog(tenant),
            "earning": _earning_rule(tenant),
            "program": _program(tenant),
        }))


@method_decorator(csrf_protect, name="dispatch")
class MemberClubRequestAccessView(APIView):
    permission_classes = [AllowAny]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, slug):
        tenant = _tenant(slug)
        if not email_links_enabled():
            return secure(Response({"detail": "O acesso por e-mail está indisponível."}, status=503))
        if _limit_public(request):
            return secure(Response({"detail": "Muitas tentativas. Tente novamente depois."}, status=429))
        if not valid_object(request, ("email",)):
            return secure(Response({"detail": "Informe somente seu e-mail."}, status=400))
        email = request.data["email"]
        if not isinstance(email, str) or not 3 <= len(email) <= 254:
            return secure(Response({"detail": "Informe um e-mail válido."}, status=400))
        email = email.strip().casefold()
        try:
            validate_email(email)
        except ValidationError:
            return secure(Response({"detail": "Informe um e-mail válido."}, status=400))

        key_hash = hashlib.sha256(
            (settings.SECRET_KEY + ":" + str(tenant.id) + ":" + email).encode()
        ).hexdigest()
        if not cache.add("fideliza:club:access:" + key_hash, 1, timeout=180):
            return _generic()
        submission = EnrollmentSubmission.objects.filter(
            tenant=tenant, email__iexact=email, withdrawn_at__isnull=True,
            email_verified_at__isnull=False, status__in=PERMITTED,
        ).order_by("-accepted_at").first()
        if submission is None:
            return _generic()
        if MemberAccessChallenge.objects.filter(
            submission=submission, expires_at__gt=timezone.now(),
            consumed_at__isnull=True,
        ).exists():
            return _generic()
        challenge_id = uuid.uuid4()
        token = make_token(challenge_id, "member")
        challenge = MemberAccessChallenge.objects.create(
            id=challenge_id, submission=submission,
            token_digest=digest(token), expires_at=timezone.now() + LINK_TTL,
        )
        from .tasks import send_member_access_email
        enqueue_email(EmailDispatch.Kind.MEMBER, challenge.id, send_member_access_email,
                      str(challenge.id))
        return _generic()


@method_decorator(csrf_protect, name="dispatch")
class MemberClubConfirmAccessView(APIView):
    permission_classes = [AllowAny]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, slug):
        tenant = _tenant(slug)
        if _limit_public(request):
            return secure(Response({"detail": "Muitas tentativas."}, status=429))
        if not (valid_object(request, ("token",)) or valid_object(request, ("token", "remember"))):
            return secure(Response({"detail": "Link inválido."}, status=400))
        remember = request.data.get("remember", False)
        if type(remember) is not bool:
            return secure(Response({"detail": "Link inválido."}, status=400))
        token = request.data["token"]
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
            return secure(Response({"detail": "Link inválido."}, status=400))
        challenge = MemberAccessChallenge.objects.select_for_update().select_related(
            "submission__tenant"
        ).filter(
            token_digest=digest(token), consumed_at__isnull=True,
            expires_at__gt=timezone.now(),
            submission__tenant_id=tenant.id,
        ).first()
        if not challenge or not _is_verified(challenge.submission, tenant.id):
            return secure(Response({"detail": "Link usado ou expirado."}, status=410))
        challenge.consumed_at = timezone.now()
        challenge.save(update_fields=["consumed_at"])
        _start_session(request, tenant, challenge.submission_id, remember)
        return secure(Response({"authenticated": True, "store_slug": tenant.slug, "remembered": remember}))


def _start_session(request, tenant, submission_id, remember):
    # Impede fixação de sessão; a sessão de lojista nunca dá acesso ao consumidor.
    request.session.cycle_key()
    ttl = REMEMBER_TTL if remember else SESSION_TTL
    request.session[SESSION_SUBMISSION] = str(submission_id)
    request.session[SESSION_TENANT] = str(tenant.id)
    request.session[SESSION_EXPIRES] = int((timezone.now() + ttl).timestamp())
    if remember:
        request.session.set_expiry(int(REMEMBER_TTL.total_seconds()))


@method_decorator(csrf_protect, name="dispatch")
class MemberClubCodeView(APIView):
    """Entrar com o código de 6 dígitos do e-mail (funciona dentro do app instalado)."""
    permission_classes = [AllowAny]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, slug):
        tenant = _tenant(slug)
        if _limit_public(request):
            return secure(Response({"detail": "Muitas tentativas. Tente novamente depois."}, status=429))
        if not (valid_object(request, ("email", "code")) or valid_object(request, ("email", "code", "remember"))):
            return secure(Response({"detail": "Informe o e-mail e o código."}, status=400))
        email, code = request.data["email"], request.data["code"]
        remember = request.data.get("remember", False)
        if (not isinstance(email, str) or not isinstance(code, str) or type(remember) is not bool
                or len(email) > 254):
            return secure(Response({"detail": "Informe o e-mail e o código."}, status=400))
        code = re.sub(r"\D", "", code)
        wrong = secure(Response({"detail": "Código incorreto ou expirado. Peça um novo."}, status=410))
        if len(code) != 6:
            return wrong
        challenge = MemberAccessChallenge.objects.select_for_update().select_related("submission").filter(
            submission__tenant_id=tenant.id, submission__email__iexact=email.strip(),
            submission__withdrawn_at__isnull=True,
            consumed_at__isnull=True, expires_at__gt=timezone.now(),
        ).order_by("-created_at").first()
        if not challenge or not _is_verified(challenge.submission, tenant.id):
            return wrong
        attempts_key = "fideliza:club:code:" + str(challenge.id)
        cache.add(attempts_key, 0, timeout=int(LINK_TTL.total_seconds()))
        try:
            attempts = cache.incr(attempts_key)
        except ValueError:
            attempts = CODE_ATTEMPTS + 1
        if attempts > CODE_ATTEMPTS:
            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=["consumed_at"])
            return wrong
        if not hmac.compare_digest(code, make_code(challenge.id)):
            return wrong
        challenge.consumed_at = timezone.now()
        challenge.save(update_fields=["consumed_at"])
        _start_session(request, tenant, challenge.submission_id, remember)
        return secure(Response({"authenticated": True, "store_slug": tenant.slug, "remembered": remember}))


def _authorized_submission(request, tenant):
    if request.session.get(SESSION_TENANT) != str(tenant.id):
        return None
    expires = request.session.get(SESSION_EXPIRES)
    if type(expires) is not int or expires <= int(timezone.now().timestamp()):
        return None
    sid = request.session.get(SESSION_SUBMISSION)
    if not isinstance(sid, str):
        return None
    try:
        sid = uuid.UUID(sid)
    except (ValueError, AttributeError):
        return None
    submission = EnrollmentSubmission.objects.select_related("terms").filter(
        pk=sid, tenant=tenant,
    ).first()
    return submission if _is_verified(submission, tenant.id) else None


def member_of_request(request, slug):
    """A loja e a participante logada no Meu Clube, ou (loja, None).

    Existe para que outra tela não precise repetir a cadeia sessão ->
    submissão verificada -> participante, que é onde um engano vira "cliente
    anônimo vendo a carteira de outra pessoa".
    """
    tenant = _tenant(slug)
    submission = _authorized_submission(request, tenant)
    if not submission:
        return tenant, None
    participant = _participant(submission)
    if participant and (participant.tenant_id != tenant.id
                        or participant.status == ProgramParticipant.Status.WITHDRAWN):
        participant = None
    return tenant, participant


class MemberClubMeView(APIView):
    permission_classes = [AllowAny]
    http_method_names = ["get", "head", "options"]

    def get(self, request, slug):
        tenant = _tenant(slug)
        submission = _authorized_submission(request, tenant)
        if not submission:
            return secure(Response({"detail": "Faça login para acessar seu clube."}, status=401))
        participant = _participant(submission)
        if participant and (
            participant.tenant_id != tenant.id
            or participant.status == ProgramParticipant.Status.WITHDRAWN
        ):
            participant = None
        active = bool(participant and participant.status == ProgramParticipant.Status.ACTIVE)
        ledger = _ledger_snapshot(tenant,participant) if active else None
        vip = _member_vip_snapshot(tenant, participant if active else None)
        cashback = _member_cashback_snapshot(tenant, participant if active else None)
        missions = _member_missions(tenant, participant if active else None)
        live = _pilot_redemption_ready(tenant) and active and ledger is not None
        from apps.sales.pilot import pilot_enabled, release_due
        counter_pilot = active and pilot_enabled(tenant)
        if counter_pilot and ledger is not None:
            # Carência vencida vira saldo liberado na própria consulta.
            from apps.points.models import PointWallet as _Wallet
            release_due(_Wallet.objects.filter(tenant=tenant, participant=participant).first())
            ledger = _ledger_snapshot(tenant, participant)
        if counter_pilot and ledger is None:
            ledger = {"points_balance": 0, "points_pending": 0, "points_expiring": 0,
                      "points_status": "counter", "transactions": []}
        published_rewards = _published_catalog(
            tenant, points_balance=ledger["points_balance"] if ledger else None,
            live=live,
        )
        redeem = None
        if counter_pilot and ledger is not None:
            # Loja com o clube: UMA decisão por recompensa, a mesma que o cupom do site e o
            # vale do caixa exigem. O motor antigo (redemption_enabled/live) não opina aqui.
            from apps.sales.redeem import channels_open, reward_availability
            redeem = channels_open(tenant)
            availability = reward_availability(tenant, available=ledger["points_balance"],
                                               pending=ledger["points_pending"])
            for item in published_rewards:
                item["availability"] = availability.get(item["id"], {
                    "state": "unavailable", "missing": 0, "site": False, "counter": False})
        return secure(Response({
            "store_name": tenant.name,
            "display_name": submission.name,
            "email": submission.email,
            "phone_last4": (participant.phone_last4 if participant else "") or submission.phone_last4,
            "birth_day": submission.birth_day,
            "birth_month": submission.birth_month,
            "marketing_opt_in": submission.marketing_opt_in,
            "session_expires_at": datetime.fromtimestamp(
                request.session.get(SESSION_EXPIRES), tz=timezone.get_current_timezone()).isoformat(),
            "offers": offers_for(tenant.id, participant.pk) if active else [],
            "status": "active" if active else (
                "paused" if participant else "awaiting_link"
            ),
            "joined_at": participant.joined_at.isoformat() if participant else None,
            "terms": terms_payload(submission.terms),
            "points_balance": ledger["points_balance"] if ledger else None,
            "points_pending": ledger["points_pending"] if ledger else None,
            "points_expiring": ledger["points_expiring"] if ledger else None,
            "points_status": (("verified" if live else "counter" if counter_pilot else "ledger_only")
                              if ledger else "not_active"),
            "redemption_place": (("counter" if _channels(tenant)["counter"] else "site") if counter_pilot else None),
            "channels": _channels(tenant),
            "program": _program(tenant),
            "site": _site(tenant, participant) if counter_pilot else None,
            "redeem": redeem,
            **vip,
            **cashback,
            "missions": missions,
            "available_rewards": published_rewards,
            "transactions": ledger["transactions"] if ledger else [],
            "redemption_enabled": live,
            "orders_verified": False,
            "note": (
                "Benefícios sujeitos a comprovação independente de pagamento e validação do canal."
                if live else
                "Catálogo disponível para consulta. Saldos internos não estão liberados; não há resgate nem cupom ativo."
            ),
        }))


@method_decorator(csrf_protect, name="dispatch")
class MemberClubLogoutView(APIView):
    permission_classes = [AllowAny]
    http_method_names = ["post", "options"]

    def post(self, request, slug):
        _tenant(slug)
        for key in (SESSION_SUBMISSION, SESSION_TENANT, SESSION_EXPIRES):
            request.session.pop(key, None)
        return secure(Response({"authenticated": False}))
