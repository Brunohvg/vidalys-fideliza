"""Resumo mensal do lojista: números do painel, sem afirmar causa."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.core.models import EmailDispatch
from apps.tenants.models import TenantMembership
from .models import CounterPilot, SaleRecord
from .summary import due_tenants, owners, scan_all, send_monthly, summary_copy
from .test_online_redemption import FLAGS, StoreFixture


@override_settings(**FLAGS)
class ClubSummaryTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.owner.email = "dona@example.invalid"
        self.owner.save(update_fields=["email"])
        # A fixture de loja não cria vínculo: aqui o dono precisa existir como responsável.
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner,
                                        role=TenantMembership.Role.OWNER)

    def add_member(self, username, email, role):
        user = get_user_model().objects.create_user(username=username, email=email)
        TenantMembership.objects.create(tenant=self.tenant, user=user, role=role)
        return user

    # ---------- quem recebe ----------

    def test_only_owner_and_admin_receive_without_repeating(self):
        self.add_member("admin", "admin@example.invalid", TenantMembership.Role.ADMIN)
        self.add_member("analista", "analista@example.invalid", TenantMembership.Role.ANALYST)
        self.add_member("repetido", "DONA@example.invalid", TenantMembership.Role.ADMIN)  # mesmo e-mail, outra caixa
        self.assertEqual(owners(self.tenant), ["dona@example.invalid", "admin@example.invalid"])

    def test_member_without_email_is_skipped(self):
        get_user_model().objects.filter(pk=self.owner.pk).update(email="")
        self.assertEqual(owners(self.tenant), [])

    # ---------- quando envia ----------

    def test_store_without_purchases_gets_no_email(self):
        self.assertEqual(send_monthly(self.tenant), "sem_movimento")
        self.assertFalse(EmailDispatch.objects.filter(kind="summary").exists())

    def test_store_with_purchases_is_queued_once_a_month(self):
        self.paid("9001", 20000)
        with mock.patch("apps.core.delivery_tracking.transaction.on_commit", lambda fn: None):
            self.assertEqual(send_monthly(self.tenant), "enfileirado")
            self.assertEqual([str(t.pk) for t in due_tenants()], [])     # já recebeu este mês
            self.assertEqual(scan_all(), {})
        self.assertEqual(EmailDispatch.objects.filter(kind="summary").count(), 1)

    def test_store_without_owner_email_is_not_queued(self):
        self.paid("9002", 20000)
        get_user_model().objects.filter(pk=self.owner.pk).update(email="")
        self.assertEqual(send_monthly(self.tenant), "sem_destinatario")
        self.assertFalse(EmailDispatch.objects.filter(kind="summary").exists())

    def test_paused_club_is_out_of_the_scan(self):
        self.paid("9003", 20000)
        CounterPilot.objects.filter(tenant=self.tenant).update(active=False)
        self.assertEqual(due_tenants(), [])

    # ---------- o que o texto diz ----------

    def test_copy_never_claims_the_club_caused_the_sales(self):
        data = {"purchases": 4, "buyers": 3, "revenue_cents": 52000, "discount_cents": 5200,
                "pulled_revenue_cents": 18000, "issued": 520, "used": 300, "came_back": 2,
                "open": {"pending": 400, "available": 1200, "reserved": 100}}
        subject, title, text = summary_copy(store="Bibelô", gift=True, data=data)
        self.assertEqual(subject, "Seu clube em 30 dias | Bibelô")
        self.assertIn("Bibelô", title)
        self.assertIn("3 clientes do clube compraram 4 vezes", text)
        self.assertIn("R$ 520,00", text)
        self.assertIn("2 clientes voltaram", text)
        self.assertIn("R$ 12,00 de saldo em aberto", text)
        for forbidden in ("trouxe", "gerou", "graças", "por causa"):
            self.assertNotIn(forbidden, text.lower())

    def test_copy_in_the_singular_and_in_points(self):
        data = {"purchases": 1, "buyers": 1, "revenue_cents": 10000, "discount_cents": 1000,
                "pulled_revenue_cents": 0, "issued": 100, "used": 0, "came_back": 1,
                "open": {"pending": 0, "available": 0, "reserved": 0}}
        _, _, text = summary_copy(store="Loja", gift=False, data=data)
        self.assertIn("1 cliente do clube comprou 1 vez", text)
        self.assertIn("100 pontos", text)
        self.assertIn("1 cliente voltou", text)
        self.assertNotIn("saldo em aberto", text)

    def test_real_numbers_come_from_the_panel(self):
        self.paid("9004", 30000)
        from .results import club_results
        data = club_results(self.tenant, days=30)
        _, _, text = summary_copy(store=self.tenant.name, gift=True, data=data)
        self.assertIn("1 cliente do clube comprou 1 vez", text)
        self.assertIn("R$ 300,00", text)                                 # o que ela gastou
        self.assertFalse(SaleRecord.objects.filter(removed_at__isnull=False).exists())
