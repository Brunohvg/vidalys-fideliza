"""As ações de cadastro de lojista, fora do Django Admin.

Isto é o mesmo que as `actions` do `MerchantRegistrationAdmin` fazem — movido
para cá porque o painel do operador precisa delas e porque regra de cadastro é
assunto do `core`, não da camada HTTP.

Duas coisas foram copiadas sem afrouxar nada, e é importante que continuem
assim:

* **A prova de correspondência.** Bloquear ou restaurar o acesso de uma conta
  JÁ confirmada exige identidade confirmada E um `MerchantEmailClaim` da caixa
  canônica. Sem as duas, a conta é pulada em silêncio. Sem isso, quem soubesse
  o e-mail de alguém poderia derrubar a conta dessa pessoa.

* **O e-mail nunca aparece inteiro.** Nem aqui, nem em log, nem na tela.

O que deliberadamente NÃO veio: excluir cadastro. É irreversível e cancelar já
resolve o caso real. Continua só no Admin, onde é um caminho deliberado.
"""
import logging

from django.db import transaction
from django.utils import timezone

from .merchant_auth import canonical_email
from .models import MerchantEmailClaim, MerchantEmailIdentity, MerchantRegistration

logger = logging.getLogger(__name__)

ACTIONS = ("cancel_pending", "block_pending", "unblock_pending",
           "block_confirmed", "unblock_confirmed")


class RegistrationOperationError(Exception):
    """Motivo em português, para mostrar a quem pediu."""


def mask(email):
    """Duas primeiras letras e o domínio. O resto nunca sai daqui."""
    try:
        local, domain = str(email).rsplit("@", 1)
    except ValueError:
        return "—"
    return local[:2] + "•••@" + domain


def _check_actor(actor):
    if actor is None or not (actor.is_active and actor.is_superuser):
        raise RegistrationOperationError("Quem aprova precisa ser superusuário ativo.")


def confirmed_identity(registration):
    """Identidade confirmada E claim da caixa canônica. As duas, ou nada."""
    identity = (MerchantEmailIdentity.objects.select_related("user")
                .filter(normalized_email=registration.normalized_email).first())
    if not identity:
        return None
    if not MerchantEmailClaim.objects.filter(
            user_id=identity.user_id,
            canonical_email=canonical_email(registration.normalized_email)).exists():
        return None
    return identity


def state_label(registration):
    if registration.blocked_at:
        return "Acesso bloqueado" if registration.consumed_at else "Cadastro bloqueado"
    if registration.cancelled_at:
        return "Cancelado"
    if registration.consumed_at:
        identity = (MerchantEmailIdentity.objects
                    .filter(normalized_email=registration.normalized_email).first())
        if not identity:
            return "Confirmado — identidade não encontrada"
        if not identity.user.tenant_memberships.exists():
            return "Confirmado — SEM VÍNCULO"
        return "Confirmado — empresa vinculada"
    if registration.expires_at <= timezone.now():
        return "Expirado"
    return "Aguardando confirmação"


def available(registration):
    """Só as ações que fazem sentido para a situação deste cadastro.

    A tela usa isto para não oferecer botão que a regra vai recusar: oferecer e
    recusar depois é pior que não oferecer.
    """
    if registration.consumed_at:
        return ["unblock_confirmed"] if registration.blocked_at else ["block_confirmed"]
    if registration.blocked_at:
        return ["unblock_pending"]
    if registration.cancelled_at:
        return ["block_pending"]
    return ["cancel_pending", "block_pending"]


@transaction.atomic
def apply(registration, action, actor):
    _check_actor(actor)
    if action not in ACTIONS:
        raise RegistrationOperationError("Ação desconhecida.")
    if action not in available(registration):
        raise RegistrationOperationError(
            "Esta ação não vale para a situação atual deste cadastro.")

    registration = (MerchantRegistration.objects.select_for_update()
                    .get(pk=registration.pk))
    now = timezone.now()

    if action == "cancel_pending":
        registration.cancelled_at = now
        registration.password_hash = "!"
        registration.save(update_fields=["cancelled_at", "password_hash"])

    elif action == "block_pending":
        registration.blocked_at = now
        registration.password_hash = "!"
        registration.save(update_fields=["blocked_at", "password_hash"])

    elif action == "unblock_pending":
        # Libera a caixa para um cadastro NOVO; o anterior segue cancelado.
        registration.blocked_at = None
        registration.cancelled_at = now
        registration.password_hash = "!"
        registration.save(update_fields=["blocked_at", "cancelled_at", "password_hash"])

    else:
        identity = confirmed_identity(registration)
        if identity is None:
            raise RegistrationOperationError(
                "Vínculo não comprovado entre este cadastro e a conta. "
                "Nada foi alterado.")
        ativo = action == "unblock_confirmed"
        if identity.user.is_active == ativo:
            raise RegistrationOperationError(
                "A conta já está nessa situação. Nada foi alterado.")
        identity.user.is_active = ativo
        identity.user.save(update_fields=["is_active"])
        registration.blocked_at = None if ativo else now
        registration.save(update_fields=["blocked_at"])

    logger.warning("registration_action acao=%s cadastro=%s actor=%s",
                   action, registration.pk, actor.pk)
    return registration
