"""Resgate: uma decisão só, por recompensa e canal, igual à que o cupom do site e o vale do caixa exigem."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.points.services import create_pending_lot
from .models import CounterPilot, DiscountRewardDraft, ProgramMode
from .pilot import release_due
from .redeem import channels_open, reward_availability
from .test_online_redemption import FLAGS, REMOTE, StoreFixture


@override_settings(**FLAGS)
class RedeemAvailabilityTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        ProgramMode.objects.filter(tenant=self.tenant).delete()                 # loja em pontos
        CounterPilot.objects.filter(tenant=self.tenant).update(counter_enabled=False)
        self.site = self.reward("Cupom R$ 10", 1000, "nuvemshop")
        self.caixa = self.reward("Vale caixa R$ 5", 500, "counter")

    def reward(self, title, cost, channels):
        return DiscountRewardDraft.objects.create(
            tenant=self.tenant, title=title, points_cost=cost, discount_cents=cost, min_order_cents=0,
            publication_status=DiscountRewardDraft.PublicationStatus.PUBLISHED, allowed_channels=channels,
            updated_by=self.owner)

    def state(self, reward, available=2000, pending=0):
        return reward_availability(self.tenant, available=available, pending=pending)[str(reward.pk)]

    def test_site_only_store_opens_site_coupon_and_never_the_counter(self):
        self.assertEqual(channels_open(self.tenant), {"paused": False, "site": True, "counter": False})
        self.assertEqual(self.state(self.site), {"state": "ready", "missing": 0, "site": True, "counter": False})
        self.assertEqual(self.state(self.caixa)["state"], "unavailable")         # vale só de caixa, caixa desligado

    def test_counter_on_opens_counter_rewards(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(counter_enabled=True)
        self.assertEqual(self.state(self.caixa), {"state": "ready", "missing": 0, "site": False, "counter": True})

    def test_missing_points_and_waiting_for_the_hold(self):
        self.assertEqual(self.state(self.site, available=400, pending=0)["state"], "missing")
        self.assertEqual(self.state(self.site, available=400, pending=0)["missing"], 600)
        self.assertEqual(self.state(self.site, available=400, pending=700)["state"], "waiting")

    def test_paused_club_and_paused_coupons(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(coupons_paused=True)
        self.assertEqual(self.state(self.site)["state"], "unavailable")
        CounterPilot.objects.filter(tenant=self.tenant).update(active=False)
        self.assertEqual(self.state(self.site)["state"], "paused")

    def test_sold_out(self):
        DiscountRewardDraft.objects.filter(pk=self.site.pk).update(max_redemptions=0)
        self.assertEqual(self.state(self.site)["state"], "sold_out")

    def test_site_only_reward_really_issues_the_coupon(self):
        from .online import issue_coupon
        now = timezone.now()
        lot, _ = create_pending_lot(participant=self.ana, channel="nuvemshop", source_reference="site:7001",
                                    eligible_amount_cents=10000, points=1500, rule_version="pilot-v1",
                                    paid_at=now, unlock_at=now, expires_at=now + timedelta(days=30),
                                    verification_digest="d" * 64)
        release_due(lot.wallet)
        self.assertTrue(self.state(self.site, available=1500)["site"])
        with REMOTE:
            coupon = issue_coupon(self.ana, reward_id=self.site.pk)           # antes: "não pode ser usada no site"
        self.assertEqual((coupon.state, coupon.points), ("issued", 1000))
