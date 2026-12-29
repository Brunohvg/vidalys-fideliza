"""O que veio do /admin para o painel.

O risco aqui é privacidade e acesso indevido, não CRUD: e-mail vazando inteiro,
e conta de lojista derrubada sem prova de que o cadastro é mesmo daquela conta.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import (MerchantEmailClaim, MerchantEmailIdentity,
                              MerchantRegistration)
from apps.core.merchant_auth import canonical_email
from apps.tenants.models import Tenant, TenantMembership


def registro(email="maria.silva@exemplo.com", **extra):
    return MerchantRegistration.objects.create(
        normalized_email=email, first_name="Maria", store_name="Loja da Maria",
        password_hash="x", expires_at=timezone.now() + timedelta(days=1), **extra)


class BackofficeTests(TestCase):
    def setUp(self):
        self.boss = get_user_model().objects.create_superuser(
            username="chefe", email="chefe@exemplo.com", password="x")
        self.client.force_login(self.boss)

    def _act(self, cadastro, action, confirm="CONFIRMO"):
        return self.client.post(reverse("operator-registration", args=[cadastro.pk]),
                                {"action": action, "confirm": confirm},
                                content_type="application/json")

    # ---------- quem entra ----------

    def test_a_merchant_never_reaches_the_backoffice(self):
        self.client.logout()
        self.client.force_login(get_user_model().objects.create_user(
            username="lojista", password="x"))
        self.assertEqual(self.client.get(reverse("operator-backoffice")).status_code, 403)

    # ---------- privacidade de quem aparece na fila ----------

    def test_the_full_email_never_leaves_the_server(self):
        registro()
        resposta = self.client.get(reverse("operator-backoffice"))
        corpo = str(resposta.content, "utf-8")
        self.assertNotIn("maria.silva@exemplo.com", corpo)
        self.assertIn("ma•••@exemplo.com", corpo)

    def test_an_account_with_a_store_is_not_in_the_queue(self):
        cadastro = registro(consumed_at=timezone.now())
        user = get_user_model().objects.create_user(username="maria", password="x")
        MerchantEmailIdentity.objects.create(
            normalized_email=cadastro.normalized_email, user=user,
            verified_at=timezone.now())
        tenant = Tenant.objects.create(name="Loja", slug="loja")
        TenantMembership.objects.create(tenant=tenant, user=user,
                                        role=TenantMembership.Role.OWNER)
        resposta = self.client.get(reverse("operator-backoffice"))
        self.assertEqual(resposta.data["totals"]["registrations"], 0)
        self.assertEqual(resposta.data["totals"]["orphans"], 0)

    def test_a_confirmed_account_without_a_store_shows_up_as_orphan(self):
        """Cadastro que parou no meio: confirmou o e-mail e nunca virou loja."""
        cadastro = registro(consumed_at=timezone.now())
        user = get_user_model().objects.create_user(username="maria", password="x")
        MerchantEmailIdentity.objects.create(
            normalized_email=cadastro.normalized_email, user=user,
            verified_at=timezone.now())
        resposta = self.client.get(reverse("operator-backoffice"))
        self.assertEqual(resposta.data["totals"]["orphans"], 1)

    # ---------- a prova de correspondência ----------

    def test_blocking_a_confirmed_account_without_proof_changes_nothing(self):
        """Sem o claim da caixa canônica, saber o e-mail derrubaria a conta."""
        cadastro = registro(consumed_at=timezone.now())
        user = get_user_model().objects.create_user(username="maria", password="x")
        MerchantEmailIdentity.objects.create(
            normalized_email=cadastro.normalized_email, user=user,
            verified_at=timezone.now())
        resposta = self._act(cadastro, "block_confirmed")
        self.assertEqual(resposta.status_code, 409)
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_with_proof_the_access_is_blocked_and_restored(self):
        cadastro = registro(consumed_at=timezone.now())
        user = get_user_model().objects.create_user(username="maria", password="x")
        MerchantEmailIdentity.objects.create(
            normalized_email=cadastro.normalized_email, user=user,
            verified_at=timezone.now())
        MerchantEmailClaim.objects.create(
            user=user, canonical_email=canonical_email(cadastro.normalized_email))

        self.assertEqual(self._act(cadastro, "block_confirmed").status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

        self.assertEqual(self._act(cadastro, "unblock_confirmed").status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    # ---------- confirmação e ações que não cabem ----------

    def test_without_the_confirmation_word_nothing_happens(self):
        cadastro = registro()
        resposta = self._act(cadastro, "cancel_pending", confirm="sim")
        self.assertEqual(resposta.status_code, 400)
        cadastro.refresh_from_db()
        self.assertIsNone(cadastro.cancelled_at)

    def test_an_action_that_does_not_fit_the_state_is_refused(self):
        """Pendente não tem acesso para bloquear: a conta nem existe ainda."""
        cadastro = registro()
        self.assertEqual(self._act(cadastro, "block_confirmed").status_code, 409)

    def test_cancelling_invalidates_the_link(self):
        cadastro = registro()
        self.assertEqual(self._act(cadastro, "cancel_pending").status_code, 200)
        cadastro.refresh_from_db()
        self.assertIsNotNone(cadastro.cancelled_at)
        self.assertEqual(cadastro.password_hash, "!")

    def test_unblocking_a_pending_box_leaves_the_old_registration_cancelled(self):
        """Liberar a caixa é permitir cadastro NOVO, não ressuscitar o antigo."""
        cadastro = registro(blocked_at=timezone.now())
        self.assertEqual(self._act(cadastro, "unblock_pending").status_code, 200)
        cadastro.refresh_from_db()
        self.assertIsNone(cadastro.blocked_at)
        self.assertIsNotNone(cadastro.cancelled_at)

    def test_deleting_a_registration_is_not_offered_here(self):
        cadastro = registro()
        resposta = self._act(cadastro, "delete_pending")
        self.assertEqual(resposta.status_code, 400)
        self.assertTrue(MerchantRegistration.objects.filter(pk=cadastro.pk).exists())
