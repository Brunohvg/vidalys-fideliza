"""Indicação: a porta do lojista e a porta da cliente.

O motor é testado em test_referral.py. Aqui está quem pode abrir cada porta,
e a regra que protege os códigos de serem adivinhados.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.participants.models import ProgramParticipant
from apps.tenants.models import Tenant, TenantMembership
from . import referral
from .models import ReferralProgram


@override_settings(SECURE_SSL_REDIRECT=False)
class ReferralProgramViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="ind-view-owner")
        self.analyst = User.objects.create_user(username="ind-view-analyst")
        self.tenant = Tenant.objects.create(name="Loja Indicação", slug="ind-view-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=self.tenant,
                                        role=TenantMembership.Role.OWNER)
        TenantMembership.objects.create(user=self.analyst, tenant=self.tenant,
                                        role=TenantMembership.Role.ANALYST)
        self.client = self._client(self.owner)

    def _client(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        client.get(reverse("auth-session"))
        return client

    def _url(self):
        return reverse("referral-program", kwargs={"tenant_id": self.tenant.id})

    def _put(self, payload, client=None):
        client = client or self.client
        client.get(reverse("auth-session"))
        return client.put(self._url(), payload, format="json",
                          HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def _body(self, **extra):
        fields = dict(active=True, referrer_points=200, friend_points=150,
                      minimum_purchase_cents=5000)
        fields.update(extra)
        return fields

    def test_starts_off_with_a_sensible_default(self):
        body = self.client.get(self._url()).json()
        self.assertFalse(body["active"])
        self.assertEqual(body["settled"], 0)
        self.assertEqual(body["waiting"], 0)
        self.assertTrue(body["pays_on_first_purchase"])

    def test_owner_turns_it_on(self):
        body = self._put(self._body()).json()
        self.assertTrue(body["active"])
        self.assertEqual(body["referrer_points"], 200)
        self.assertEqual(body["friend_points"], 150)
        self.assertTrue(ReferralProgram.objects.get(tenant=self.tenant).active)

    def test_turning_it_on_with_no_reward_for_anyone_is_refused(self):
        """Um botão que não faz nada é pior que um botão desligado."""
        answer = self._put(self._body(referrer_points=0, friend_points=0))
        self.assertEqual(answer.status_code, 400)

    def test_off_with_no_reward_is_fine(self):
        self.assertEqual(
            self._put(self._body(active=False, referrer_points=0, friend_points=0)).status_code,
            200)

    def test_analyst_cannot_configure(self):
        self.assertEqual(self._put(self._body(), client=self._client(self.analyst)).status_code,
                         403)

    def test_rejects_values_out_of_range(self):
        for payload in (self._body(referrer_points=-1), self._body(friend_points=10**9),
                        self._body(minimum_purchase_cents=-5), self._body(active="sim")):
            self.assertEqual(self._put(payload).status_code, 400)

    def test_rejects_unexpected_fields(self):
        payload = self._body()
        payload["bonus"] = 10
        self.assertEqual(self._put(payload).status_code, 400)

    def test_other_tenant_cannot_configure_this_store(self):
        """404, não 403: dizer "proibido" confirmaria que esta loja existe."""
        stranger = get_user_model().objects.create_user(username="ind-stranger")
        other = Tenant.objects.create(name="Outra", slug="ind-view-outra",
                                      platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=stranger, tenant=other,
                                        role=TenantMembership.Role.OWNER)
        self.assertEqual(self._put(self._body(), client=self._client(stranger)).status_code, 404)


@override_settings(SECURE_SSL_REDIRECT=False)
class MemberReferralViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="ind-member-owner")
        self.tenant = Tenant.objects.create(name="Loja Indicação", slug="ind-member-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=self.tenant,
                                        role=TenantMembership.Role.OWNER)
        ReferralProgram.objects.create(tenant=self.tenant, active=True, referrer_points=200,
                                       friend_points=150, minimum_purchase_cents=5000,
                                       updated_by=self.owner)
        self.ana = self._member("Ana")

    def _member(self, name):
        joined = timezone.now() - timedelta(days=40)
        person = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name=name,
            contact_email=f"{name.lower()}@example.invalid", consent_at=joined,
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1", status=ProgramParticipant.Status.ACTIVE)
        ProgramParticipant.objects.filter(pk=person.pk).update(joined_at=joined)
        return ProgramParticipant.objects.get(pk=person.pk)

    def test_anonymous_sees_no_code(self):
        """Cliente anônimo não pode ver a carteira - nem o convite - de ninguém."""
        answer = APIClient().get(reverse("member-referral", kwargs={"slug": self.tenant.slug}))
        self.assertEqual(answer.status_code, 401)

    def test_anonymous_cannot_use_a_code(self):
        answer = APIClient().post(
            reverse("member-referral-use", kwargs={"slug": self.tenant.slug}),
            {"code": referral.code_for(self.ana).code}, format="json")
        self.assertIn(answer.status_code, (401, 403))
