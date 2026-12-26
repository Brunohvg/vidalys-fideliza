"""Adesão pública por loja: o provedor só tem freio de emergência."""
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.tenants.models import Tenant
from .enrollment_models import ProgramTerms
from .signup_gate import public_signup_open, signup_blockers

NOTICE = "Tratamos seus dados apenas para operar o clube. " * 4


class SignupGateTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(
            name="Loja Piloto", slug="loja-piloto", status=Tenant.Status.ACTIVE)

    def terms(self, *, notice=NOTICE, active=True):
        return ProgramTerms.objects.create(
            tenant=self.tenant, version="v1", title="Regulamento", body="Regras do clube.",
            privacy_notice=notice, active=active, approved_at=timezone.now())

    def test_store_with_published_terms_opens_on_its_own(self):
        terms = self.terms()
        self.assertTrue(public_signup_open(self.tenant, terms=terms))
        self.assertEqual(signup_blockers(self.tenant, terms=terms), [])

    def test_without_terms_the_blocker_says_what_to_do(self):
        self.assertFalse(public_signup_open(self.tenant))
        self.assertIn("Publique o regulamento", signup_blockers(self.tenant)[0])

    def test_short_privacy_notice_is_named_as_the_reason(self):
        terms = self.terms(notice="Cuidamos dos seus dados.")
        self.assertFalse(public_signup_open(self.tenant, terms=terms))
        self.assertIn("aviso de privacidade", signup_blockers(self.tenant, terms=terms)[0])

    def test_draft_store_keeps_inviting_as_before(self):
        # As rotas públicas já filtram por loja ativa; o portão não repete isso,
        # senão fecharia a adesão de lojas que hoje podem convidar.
        Tenant.objects.filter(pk=self.tenant.pk).update(status=Tenant.Status.DRAFT)
        self.tenant.refresh_from_db()
        self.assertTrue(public_signup_open(self.tenant, terms=self.terms()))

    def test_one_store_open_does_not_open_another(self):
        other = Tenant.objects.create(name="Outra", slug="outra", status=Tenant.Status.ACTIVE)
        self.terms()
        self.assertTrue(public_signup_open(self.tenant))
        self.assertFalse(public_signup_open(other))        # isolamento por loja

    @override_settings(FIDELIZA_PUBLIC_SIGNUP_ENABLED=False)
    def test_provider_brake_still_closes_everything(self):
        terms = self.terms()
        self.assertFalse(public_signup_open(self.tenant, terms=terms))
        self.assertIn("provedor", signup_blockers(self.tenant, terms=terms)[0])
