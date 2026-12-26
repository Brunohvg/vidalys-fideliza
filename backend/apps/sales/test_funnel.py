"""O número que diz se o clube está produzindo, e não só configurado.

O risco aqui é contar na tabela errada: pedido do site que dá crédito não cria
`SaleRecord`, cria lote. Quase todos estes testes existem para prender isso.
"""
from django.test import TestCase, override_settings

from apps.nuvemshop.order_webhook_models import OrderWebhookEvent
from apps.sales.funnel import site_funnel
from apps.sales.models import SaleRecord
from apps.sales.test_online_redemption import FLAGS, StoreFixture


@override_settings(**FLAGS)
class SiteFunnelTests(StoreFixture, TestCase):
    def park(self, reference, state=SaleRecord.State.AWAITING_MEMBER):
        return SaleRecord.objects.create(
            tenant=self.tenant, participant=None, channel=SaleRecord.Channel.NUVEMSHOP,
            external_reference=reference, eligible_amount_cents=10000, state=state)

    def event(self, order_id, key):
        return OrderWebhookEvent.objects.create(
            tenant=self.tenant, store_id="555", order_id=order_id,
            topic=OrderWebhookEvent.Topic.PAID, dedupe_key=key)

    def test_a_credited_order_counts_even_without_a_sale_record(self):
        """O caso que me enganou: crédito do site não passa por SaleRecord."""
        self.paid("9100", 10000)
        data = site_funnel(self.tenant)
        self.assertEqual(data["credited"], 1)
        self.assertEqual(data["missed"], 0)
        self.assertIn("todos geraram crédito", data["headline"])

    def test_a_parked_order_is_counted_as_missed_with_the_reason(self):
        self.park("9200")
        data = site_funnel(self.tenant)
        self.assertEqual((data["credited"], data["missed"]), (0, 1))
        self.assertEqual(data["blocked"][0]["reason"], "quem comprou ainda não é do clube")
        self.assertIn("não geraram crédito", data["headline"])

    def test_the_headline_names_the_biggest_reason_first(self):
        for index in range(3):
            self.park(f"93{index}")
        self.park("9400", state=SaleRecord.State.REJECTED)
        data = site_funnel(self.tenant)
        self.assertEqual(data["missed"], 4)
        self.assertEqual(data["blocked"][0]["reason"], "quem comprou ainda não é do clube")

    def test_a_repeated_notice_for_one_order_is_one_order(self):
        self.event("9500", "k1")
        self.event("9500", "k2")          # a Nuvemshop reenvia o mesmo pedido
        self.event("9600", "k3")
        self.assertEqual(site_funnel(self.tenant)["orders_arrived"], 2)

    def test_a_removed_sale_stops_counting_as_missed(self):
        sale = self.park("9700")
        data = site_funnel(self.tenant)
        self.assertEqual(data["missed"], 1)
        from django.utils import timezone
        SaleRecord.objects.filter(pk=sale.pk).update(removed_at=timezone.now())
        self.assertEqual(site_funnel(self.tenant)["missed"], 0)

    def test_with_nothing_in_the_period_it_does_not_invent_a_diagnosis(self):
        data = site_funnel(self.tenant)
        self.assertEqual((data["orders_arrived"], data["credited"], data["missed"]), (0, 0, 0))
        self.assertEqual(data["headline"], "Nenhum pedido chegou neste período.")
        self.assertEqual(data["blocked"], [])

    def test_backfill_is_not_a_notice_that_arrived(self):
        """Reconciliação é entrada nossa, não aviso da Nuvemshop."""
        OrderWebhookEvent.objects.create(
            tenant=self.tenant, store_id="555", order_id="9800",
            topic=OrderWebhookEvent.Topic.BACKFILL, dedupe_key="k9")
        self.assertEqual(site_funnel(self.tenant)["orders_arrived"], 0)

    def test_it_reports_how_many_members_the_store_has(self):
        self.assertEqual(site_funnel(self.tenant)["members_active"], 1)
