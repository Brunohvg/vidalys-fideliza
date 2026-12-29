"""Ativação interna após consentimento e prova de e-mail, sem exigir Nuvemshop.

A feature flag fica OFF até a homologação manual. Nunca credita pontos e
nunca transforma compradores importados em participantes sem autorização.
"""
import logging

from django.conf import settings
from django.db import transaction
from apps.tenants.models import Tenant
from apps.customers.services import IdentityConflict, attach_verified_contact

from .email_proof import digest
from .enrollment_models import EnrollmentEmailChallenge, EnrollmentSubmission
from .models import ProgramParticipant

logger = logging.getLogger(__name__)


def _prove_email(tenant, participant_id, email) -> None:
    """Comprova o e-mail de uma participação que JÁ existia antes da confirmação.

    Sem isto o participante fica sem VerifiedCustomerContact e, mesmo tendo
    confirmado o e-mail, nunca pode ser vinculado a uma venda de balcão, ligado
    a um canal, receber cupom ou pontuar: todas essas rotinas exigem
    `verified_contacts`. É idempotente — reconfirmar não duplica o contato.

    Tolera IdentityConflict de propósito: a participação é anterior e não pode
    ser desfeita por uma divergência de identidade descoberta agora.
    """
    try:
        attach_verified_contact(
            tenant_id=tenant.pk, participant_id=participant_id,
            email=email, proof_method="email_otp",
        )
    except IdentityConflict:
        # Mesmo e-mail comprovado sob outra identidade nesta loja: não dá para
        # decidir aqui sem arriscar unir duas pessoas. A loja revisa manualmente.
        logger.warning(
            "contato nao comprovado na confirmacao: tenant=%s participante=%s",
            tenant.pk, participant_id,
        )


def club_activates_on_email(tenant_id) -> bool:
    """Loja com o clube configurado: e-mail confirmado JÁ É participação ativa, sem aprovação
    nem vínculo com a Nuvemshop (que vira complemento). Sem clube, vale a flag antiga."""
    from apps.sales.models import CounterPilot
    return (getattr(settings, "FIDELIZA_STANDALONE_MEMBERSHIP_ENABLED", False)
            or CounterPilot.objects.filter(tenant_id=tenant_id).exists())


@transaction.atomic
def activate_standalone_after_email(token: str) -> bool:
    challenge = EnrollmentEmailChallenge.objects.filter(
        token_digest=digest(token), purpose=EnrollmentEmailChallenge.Purpose.VERIFY,
        consumed_at__isnull=False,
    ).values("submission_id", "submission__tenant_id").first()
    if not challenge or not club_activates_on_email(challenge["submission__tenant_id"]):
        return False
    outcome = activate_verified_submission(challenge["submission_id"])
    # Participação ativa com e-mail confirmado: pedidos do site feitos depois da adesão contam.
    member = EnrollmentSubmission.objects.filter(pk=challenge["submission_id"]).values_list(
        "participant_id", flat=True).first()
    if member:
        from apps.sales.online import queue_credit_since_join
        queue_credit_since_join(member)
    # Cadastro feito pela loja: a participação já existia; agora o e-mail também está confirmado.
    return outcome in ("created", "joined_existing", "skipped:already_member")


@transaction.atomic
def activate_verified_submission(submission_id) -> str:
    """Ativa um cadastro com aceite e e-mail confirmado que ainda não virou participante.

    "created": nova participação ativa. "joined_existing": já havia participação ATIVA com o
    mesmo e-mail nesta loja (cadastro repetido): o cadastro passa a apontar para ela, sem
    criar outra pessoa. Outros resultados ("skipped:<motivo>") não mudam nada.
    Usado na confirmação do e-mail e pelo comando activate_verified_members.
    """
    sub = EnrollmentSubmission.objects.select_related("tenant", "terms").get(pk=submission_id)
    # Trava do tenant impede corrida de dois aceites do mesmo e-mail.
    tenant = Tenant.objects.select_for_update().get(pk=sub.tenant_id)
    submission = EnrollmentSubmission.objects.select_for_update().get(pk=sub.id)
    if tenant.status != Tenant.Status.ACTIVE:
        return "skipped:store_inactive"
    if (submission.status != EnrollmentSubmission.Status.EMAIL_VERIFIED
            or submission.email_verified_at is None):
        return "skipped:not_verified"
    if submission.withdrawn_at is not None:
        return "skipped:withdrawn"
    if submission.participant_id is not None:
        # Cadastro feito pela loja: participação já existia; o e-mail confirmado fecha o cadastro
        # (sai de "Solicitações", que é só para exceções) E comprova o contato.
        submission.status = EnrollmentSubmission.Status.MEMBER
        submission.save(update_fields=["status"])
        _prove_email(tenant, submission.participant_id, submission.email)
        return "skipped:already_member"
    # Uma pessoa já inscrita neste mesmo tenant não vira outra por novo formulário.
    same = list(ProgramParticipant.objects.filter(
        tenant=tenant, contact_email__iexact=submission.email,
        status__in=(ProgramParticipant.Status.ACTIVE, ProgramParticipant.Status.PAUSED),
    )[:2])
    if same:
        if len(same) != 1 or same[0].status != ProgramParticipant.Status.ACTIVE:
            return "skipped:existing_needs_review"
        if EnrollmentSubmission.objects.filter(participant=same[0]).exists():
            return "skipped:duplicate_signup"     # a pessoa já entra pelo cadastro anterior
        submission.participant = same[0]
        submission.status = EnrollmentSubmission.Status.MEMBER
        submission.save(update_fields=["participant", "status"])
        _prove_email(tenant, same[0].pk, submission.email)
        return "joined_existing"
    participant = ProgramParticipant.objects.create(
        tenant=tenant, external_customer_id=None,
        display_name=submission.name, contact_email=submission.email,
        consent_at=submission.accepted_at,
        consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
        terms_version=submission.terms.version,
        status=ProgramParticipant.Status.ACTIVE,
    )
    submission.participant = participant
    submission.status = EnrollmentSubmission.Status.MEMBER
    submission.save(update_fields=["participant", "status"])
    from .phone import copy_submission_phone
    copy_submission_phone(submission, participant)
    # Participação recém-criada: um conflito aqui tem de desfazer tudo (atomic),
    # e não virar um participante sem contato comprovado. Por isso não é _prove_email.
    attach_verified_contact(
        tenant_id=tenant.pk, participant_id=participant.pk,
        email=submission.email, proof_method="email_otp",
    )
    return "created"


def pending_reason(submission) -> str:
    """Por que um cadastro com e-mail confirmado não virou participação (só leitura).

    "not_activated": nada impede, a ativação só não rodou (ex.: cadastro anterior ao clube).
    "duplicate": já existe participação ativa com o mesmo e-mail e outro cadastro.
    "existing_needs_review": há participação pausada ou mais de uma com o mesmo e-mail.
    """
    same = list(ProgramParticipant.objects.filter(
        tenant_id=submission.tenant_id, contact_email__iexact=submission.email,
        status__in=(ProgramParticipant.Status.ACTIVE, ProgramParticipant.Status.PAUSED),
    )[:2])
    if not same:
        return "not_activated"
    if len(same) != 1 or same[0].status != ProgramParticipant.Status.ACTIVE:
        return "existing_needs_review"
    if EnrollmentSubmission.objects.filter(participant=same[0]).exists():
        return "duplicate"
    return "not_activated"
