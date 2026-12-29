"""Crédito de bônus de campanha: grupo de comparação intocado, orçamento e idempotência.

Até esta mudança campanha nunca pagava nada — só aparecia no Meu Clube. Os
testes aqui existem para que o caminho novo não vire uma porta lateral que
escapa do teto de orçamento nem contamine a medição de resultado.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.participants.enrollment_models import (
    EnrollmentInvite, EnrollmentSubmission, ProgramTerms,
)
from apps.participants.models import ProgramParticipant
from apps.points.models import PointLot
from apps.tenants.models import Tenant, TenantMembership
from .campaign_credit import CampaignCreditBlocked, grant_campaign_bonus, recipients
from .campaign_engine import params_of, split
from .models import CounterPilot, PointCampaignDraft, PointRuleDraft

FLAGS = {"FIDELIZA_LEDGER_WRITES_ENABLED": True, "FIDELIZA_POINTS_WRITES_ENABLED": True}


@override_settings(SECURE_SSL_REDIRECT=False, **FLAGS)
class CampaignCreditTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="camp-owner")
        self.tenant = Tenant.objects.create(name="Loja Campanha", slug="camp-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=self.tenant,
                                        role=TenantMembership.Role.OWNER)
        PointRuleDraft.objects.create(tenant=self.tenant, points=2, per_cents=100, hold_days=0,
                                      validity_days=365, updated_by=self.owner)
        self.pilot = CounterPilot.objects.create(
            tenant=self.tenant, active=True, per_sale_cap_points=5_000,
            budget_points=100_000, updated_by=self.owner,
        )
        self.people = [self._member(i) for i in range(12)]
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.owner)

    def _member(self, i):
        joined = timezone.now() - timedelta(days=40)
        p = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name=f"Cliente {i}", contact_email=f"c{i}@example.invalid",
            external_customer_id=None, consent_at=joined,
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1", status=ProgramParticipant.Status.ACTIVE,
        )
        ProgramParticipant.objects.filter(pk=p.pk).update(joined_at=joined)
        return ProgramParticipant.objects.get(pk=p.pk)

    def _campaign(self, **extra):
        today = timezone.localdate()
        fields = dict(
            tenant=self.tenant, goal=PointCampaignDraft.Goal.RECURRENCE, bonus_points=100,
            max_customers=50, holdout_percent=0, starts_on=today - timedelta(days=1),
            ends_on=today + timedelta(days=10), updated_by=self.owner,
            published_at=timezone.now(),
        )
        fields.update(extra)
        return PointCampaignDraft.objects.create(**fields)

    def _post(self, campaign):
        self.client.get(reverse("auth-session"))
        return self.client.post(
            reverse("point-campaign-credit",
                    kwargs={"tenant_id": self.tenant.id, "campaign_id": campaign.id}),
            {}, format="json", HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )

    # ---------- o que não pode mudar ----------

    def test_comparison_group_never_receives_the_bonus(self):
        """Creditar no grupo de comparação destrói a única medida honesta que temos."""
        campaign = self._campaign(holdout_percent=50)
        ids = [p.pk for p in self.people]
        treated, control = split(campaign.id, ids, 50, 50)
        self.assertTrue(control, "o teste precisa de um grupo de comparação não vazio")

        grant_campaign_bonus(campaign=campaign, operator=self.owner)

        paid = set(PointLot.objects.filter(tenant=self.tenant, channel="campaign")
                   .values_list("wallet__participant_id", flat=True))
        self.assertEqual(paid, set(treated))
        self.assertFalse(paid & set(control), "ninguém da comparação pode ter recebido")

    def test_running_twice_does_not_pay_twice(self):
        campaign = self._campaign()
        first = grant_campaign_bonus(campaign=campaign, operator=self.owner)
        self.assertEqual(first["granted"], len(self.people))

        second = grant_campaign_bonus(campaign=campaign, operator=self.owner)
        self.assertEqual(second["granted"], 0)
        self.assertEqual(second["points"], 0)
        self.assertEqual(
            PointLot.objects.filter(tenant=self.tenant, channel="campaign").count(),
            len(self.people),
        )
        self.assertEqual(recipients(campaign), [])

    def test_budget_stops_the_credit_instead_of_bursting(self):
        """Com orçamento para 3, paga 3 e diz quantos ficaram de fora."""
        CounterPilot.objects.filter(pk=self.pilot.pk).update(budget_points=300)
        campaign = self._campaign(bonus_points=100)
        out = grant_campaign_bonus(campaign=campaign, operator=self.owner)
        self.assertEqual(out["granted"], 3)
        self.assertEqual(out["points"], 300)
        self.assertEqual(out["skipped_budget"], len(self.people) - 3)
        self.assertEqual(out["budget_left"], 0)

    def test_bonus_lot_records_no_purchase_amount(self):
        """Bônus não tem compra por trás: gravar valor inventado sujaria o ledger."""
        grant_campaign_bonus(campaign=self._campaign(), operator=self.owner)
        lot = PointLot.objects.filter(tenant=self.tenant, channel="campaign").first()
        self.assertEqual(lot.eligible_amount_cents, 0)
        self.assertEqual(lot.points_issued, 100)

    # ---------- portas de entrada ----------

    def test_draft_and_paused_club_cannot_pay(self):
        rascunho = self._campaign(published_at=None)
        with self.assertRaises(CampaignCreditBlocked):
            grant_campaign_bonus(campaign=rascunho, operator=self.owner)

        CounterPilot.objects.filter(pk=self.pilot.pk).update(active=False)
        with self.assertRaises(CampaignCreditBlocked):
            grant_campaign_bonus(campaign=self._campaign(), operator=self.owner)

    def test_overdue_subscription_stops_the_bonus(self):
        """Bônus de campanha é crédito novo, e dos grandes: um clique paga a base.

        A regra da cobrança diz que loja em atraso não concede crédito novo. O
        ledger não pergunta pela assinatura, de propósito - é o que mantém
        resgate, estorno e vencimento funcionando para a cliente mesmo com o
        lojista atrasado. Então este caminho tem de perguntar sozinho, e por um
        bom tempo não perguntava.
        """
        from apps.billing.models import Plan, Subscription
        plano = Plan.objects.create(code="clube-100", name="Clube 100",
                                    price_cents=4900, max_participants=100)
        Subscription.objects.create(tenant=self.tenant, plan=plano,
                                    state=Subscription.State.TRIALING,
                                    trial_ends_at=timezone.now() - timedelta(minutes=1))
        antes = PointLot.objects.filter(tenant=self.tenant).count()
        with self.assertRaises(CampaignCreditBlocked):
            grant_campaign_bonus(campaign=self._campaign(), operator=self.owner)
        self.assertEqual(PointLot.objects.filter(tenant=self.tenant).count(), antes)

    def test_endpoint_pays_and_reports_who_received(self):
        campaign = self._campaign(bonus_points=50)
        response = self._post(campaign)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["granted"], len(self.people))
        self.assertEqual(response.data["points"], 50 * len(self.people))
        # points_credited era fixo em False mesmo depois de pagar.
        self.assertEqual(response.data["campaign"]["points_credited"], len(self.people))

    def test_birthday_campaign_only_reaches_who_informed_the_month(self):
        today = timezone.localdate()
        aniversariante = self.people[0]
        terms = ProgramTerms.objects.create(
            tenant=self.tenant, version="v1", title="Regulamento", body="Texto.",
            approved_at=timezone.now(),
        )
        invite = EnrollmentInvite.objects.create(
            tenant=self.tenant, terms=terms, token_digest="d" * 64,
            expires_at=timezone.now() + timedelta(days=1),
        )
        EnrollmentSubmission.objects.create(
            tenant=self.tenant, invitation=invite, terms=terms, terms_digest="e" * 64,
            participant=aniversariante, email=aniversariante.contact_email,
            name=aniversariante.display_name, accepted_at=timezone.now(),
            birth_month=today.month, birth_day=1,
            status=EnrollmentSubmission.Status.MEMBER,
        )
        campaign = self._campaign(goal=PointCampaignDraft.Goal.BIRTHDAY, starts_on=today)
        out = grant_campaign_bonus(campaign=campaign, operator=self.owner)
        self.assertEqual(out["granted"], 1)
        paid = list(PointLot.objects.filter(tenant=self.tenant, channel="campaign")
                    .values_list("wallet__participant_id", flat=True))
        self.assertEqual(paid, [aniversariante.pk])
