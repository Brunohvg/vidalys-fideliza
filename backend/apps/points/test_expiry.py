"""Vencimento registrado: o extrato passa a dizer por que o saldo caiu.

Antes desta rotina o saldo já ignorava lote vencido - o número na tela estava
certo - mas nada era escrito. A cliente via o saldo encolher sem explicação e o
relatorio do lojista marcava zero expirado para sempre.
"""
import hashlib
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.participants.models import ProgramParticipant
from apps.sales.models import CounterPilot
from apps.tenants.models import Tenant
from .expiry import expire_due
from .models import PointEvent, PointLot
from .services import create_pending_lot, lot_balances, transition_points


@override_settings(FIDELIZA_POINTS_WRITES_ENABLED=True, FIDELIZA_LEDGER_WRITES_ENABLED=True)
class ExpiryTests(TestCase):
    def setUp(self):
        dono = get_user_model().objects.create_user(username="dono-expiracao")
        self.tenant = Tenant.objects.create(name="Loja Validade", slug="loja-validade",
                                            status=Tenant.Status.ACTIVE)
        CounterPilot.objects.create(tenant=self.tenant, active=True,
                                    per_sale_cap_points=5000, updated_by=dono)
        agora = timezone.now()
        self.ana = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name="Ana", contact_email="ana@example.invalid",
            consent_at=agora - timedelta(days=400),
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1", status=ProgramParticipant.Status.ACTIVE)
        # joined_at é auto_now_add, e a compra que gerou os pontos tem de ser
        # posterior à entrada dela no clube: sem isto a cliente "entrou hoje" e
        # nenhuma compra antiga o bastante para ter vencido seria aceita.
        ProgramParticipant.objects.filter(pk=self.ana.pk).update(joined_at=agora - timedelta(days=400))
        self.ana.refresh_from_db()

    def lote(self, *, pontos, ref):
        """Um lote válido, com a carência já cumprida, pronto para ser liberado.

        Nasce sempre dentro da validade: o motor recusa liberar ou reservar um
        lote vencido, e é assim na vida real - os pontos circulam primeiro e
        vencem depois. Para olhar o depois, use `depois`.
        """
        pago = timezone.now() - timedelta(days=300)
        lot, _ = create_pending_lot(
            participant=self.ana, channel="counter", source_reference=ref,
            eligible_amount_cents=pontos * 50, points=pontos, rule_version="v1-teste",
            paid_at=pago, unlock_at=pago, expires_at=timezone.now() + timedelta(days=60),
            verification_digest=hashlib.sha256(ref.encode()).hexdigest())
        return lot

    def depois(self, *, dias=61):
        """O instante em que olhamos a fila, lá na frente.

        O lote não pode envelhecer por UPDATE: no PostgreSQL um gatilho proíbe
        qualquer alteração em lote do ledger, e com razão. Quem viaja no tempo
        aqui é a pergunta, não o dado - `expire_due` recebe o agora de fora
        exatamente para isto.
        """
        return timezone.now() + timedelta(days=dias)

    def test_lote_vencido_vira_linha_no_extrato(self):
        lot = self.lote(pontos=300, ref="counter:venceu")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RELEASE, amount=300,
                          idempotency_key="release:venceu")
        self.assertEqual(lot_balances(lot)["available"], 300)

        self.assertEqual(expire_due(self.depois()), {"lotes": 1, "pontos": 300})
        self.assertEqual(sum(lot_balances(lot).values()), 0)
        evento = PointEvent.objects.get(lot=lot, kind=PointEvent.Kind.EXPIRE_AVAILABLE)
        self.assertEqual(evento.amount, 300)

        # Rodar de novo no dia seguinte não baixa nada outra vez.
        self.assertEqual(expire_due(self.depois(dias=62)), {"lotes": 0, "pontos": 0})
        self.assertEqual(PointEvent.objects.filter(lot=lot).count(), 3)

    def test_pendente_e_disponivel_caem_cada_um_na_sua_linha(self):
        lot = self.lote(pontos=500, ref="counter:misto")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RELEASE, amount=200,
                          idempotency_key="release:misto")          # 200 livres, 300 em carência

        self.assertEqual(expire_due(self.depois()), {"lotes": 1, "pontos": 500})
        self.assertEqual(PointEvent.objects.get(
            lot=lot, kind=PointEvent.Kind.EXPIRE_PENDING).amount, 300)
        self.assertEqual(PointEvent.objects.get(
            lot=lot, kind=PointEvent.Kind.EXPIRE_AVAILABLE).amount, 200)

    def test_lote_dentro_da_validade_nao_e_tocado(self):
        lot = self.lote(pontos=400, ref="counter:vigente")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RELEASE, amount=400,
                          idempotency_key="release:vigente")
        self.assertEqual(expire_due(), {"lotes": 0, "pontos": 0})
        self.assertEqual(lot_balances(lot)["available"], 400)

    def test_o_que_volta_de_um_cupom_cancelado_vence_depois(self):
        """Reservado fica de fora, e o que o cupom devolver é baixado na volta seguinte.

        É por isso que a fila olha o saldo, e não se o lote já expirou uma vez:
        um lote baixado em janeiro pode receber pontos de volta em março.
        """
        lot = self.lote(pontos=600, ref="counter:preso")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RELEASE, amount=600,
                          idempotency_key="release:preso")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RESERVE, amount=600,
                          idempotency_key="reserve:preso")           # cupom na mão dela
        self.assertEqual(expire_due(self.depois()), {"lotes": 0, "pontos": 0})   # preso no cupom
        self.assertEqual(lot_balances(lot)["reserved"], 600)

        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.CANCEL_RESERVE, amount=600,
                          idempotency_key="cancel:preso")             # cupom cancelado
        self.assertEqual(expire_due(self.depois()), {"lotes": 1, "pontos": 600})
        self.assertEqual(sum(lot_balances(lot).values()), 0)
