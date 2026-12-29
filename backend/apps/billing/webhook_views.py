"""O aviso que o Mercado Pago manda quando uma assinatura muda.

Três coisas que esta rota tem que fazer certo, e que são o motivo de ela existir
separada do resto:

1. **Não confiar no corpo.** A assinatura HMAC é conferida ANTES de ler
   qualquer coisa. Sem segredo configurado, nada passa.
2. **Não processar duas vezes.** O Mercado Pago reenvia. `BillingEvent` tem
   chave única por (provedor, id externo) desde a fase 5 exatamente para isto.
3. **Não acreditar no que veio.** O aviso diz só "mudou alguma coisa no recurso
   X". O estado real é buscado na API, com o nosso token. Deixar o corpo do
   webhook definir estado de assinatura seria deixar quem conhece o id decidir
   se uma loja está paga.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import intents, mercadopago
from .models import BillingEvent, Subscription

logger = logging.getLogger(__name__)

# Quanto um pagamento avulso compra. Pix e boleto não renovam sozinhos: cada
# pagamento é um mês, e o lojista volta a pagar no mês seguinte.
ONE_OFF_CYCLE = timedelta(days=30)

# Como o Mercado Pago chama o estado da assinatura, e como ele vira o nosso.
PREAPPROVAL_STATE = {
    "authorized": Subscription.State.ACTIVE,
    "paused": Subscription.State.PAST_DUE,
    "cancelled": Subscription.State.CANCELED,
    "pending": Subscription.State.TRIALING,
}


class MercadoPagoWebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []        # o Mercado Pago não tem sessão aqui
    http_method_names = ["post", "options"]

    @csrf_exempt
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def post(self, request):
        if not mercadopago.verify_signature(body=request.body, headers=request.headers):
            # Sem detalhe no corpo: quem manda assinatura errada não precisa
            # saber por que falhou.
            logger.warning("mercadopago_webhook_signature_rejected")
            return Response(status=401)

        data = request.data if isinstance(request.data, dict) else {}
        topic = str(data.get("type") or data.get("topic") or "")
        inner = data.get("data") if isinstance(data.get("data"), dict) else {}
        resource_id = str(inner.get("id") or "")
        if not topic or not resource_id:
            return Response(status=400)

        event, created = BillingEvent.objects.get_or_create(
            provider=Subscription.Provider.MERCADOPAGO, external_id=resource_id,
            defaults={"kind": topic})
        if not created and event.processed_at:
            # Reenvio do mesmo aviso. 200 para o Mercado Pago parar de tentar.
            return Response(status=200)

        try:
            resource = mercadopago.fetch_resource(topic, resource_id)
        except mercadopago.MercadoPagoError:
            logger.warning("mercadopago_webhook_fetch_failed topic=%s", topic)
            return Response(status=503)       # o Mercado Pago tenta de novo
        if resource is None:
            event.processed_at = timezone.now()
            event.save(update_fields=["processed_at"])
            return Response(status=200)       # tópico que não nos interessa

        self._apply(event, topic, resource)
        return Response(status=200)

    def _find(self, topic, resource):
        """De qual loja é esta assinatura. Duas vias, nesta ordem.

        1. Já ligada antes: achamos pelo id da assinatura no provedor. É o caso
           de todo aviso depois do primeiro — renovação, atraso, cancelamento.
        2. Primeira vez: não existe referência nossa, porque a assinatura
           nasceu no checkout do Mercado Pago. Casamos com a intenção que o
           lojista abriu ao clicar em assinar.

        Não achar é um resultado legítimo, não um erro a contornar: a
        assinatura fica sem dono e aparece na retaguarda para alguém olhar.
        """
        # Referência nossa, quando existe. Só o caminho por API carimba uma,
        # mas honrar continua certo: o valor vem da API do Mercado Pago, não
        # do corpo do aviso, e é o identificador mais direto que existe.
        reference = str(resource.get("external_reference") or "")
        if reference:
            nossa = (Subscription.objects.select_for_update()
                     .filter(provider=Subscription.Provider.MERCADOPAGO,
                             external_reference=reference).first())
            if nossa is not None:
                return nossa

        preapproval_id = str(resource.get("id") or "")
        if preapproval_id:
            ligada = (Subscription.objects.select_for_update()
                      .filter(provider=Subscription.Provider.MERCADOPAGO,
                              external_reference=preapproval_id).first())
            if ligada is not None:
                return ligada
        if topic == "payment":
            # Pix ou boleto: não há assinatura no Mercado Pago, há um pagamento
            # avulso carimbado com a loja. A referência vem da API, não do
            # corpo do aviso - quem só conhece o id não escolhe loja.
            tenant_id = mercadopago.tenant_from_reference(
                resource.get("external_reference"))
            if not tenant_id:
                return None
            return (Subscription.objects.select_for_update()
                    .filter(tenant_id=tenant_id).first())
        if topic != "subscription_preapproval":
            return None
        intent = intents.match_for(
            payer_email=(resource.get("payer_email")
                         or (resource.get("payer") or {}).get("email")),
            mercadopago_plan_id=str(resource.get("preapproval_plan_id") or ""))
        if intent is None:
            return None
        return intents.bind(intent, preapproval_id)

    @transaction.atomic
    def _apply(self, event, topic, resource):
        subscription = self._find(topic, resource)
        if subscription is None:
            # Ninguém reclamou esta assinatura. Marcamos como processado para
            # não reprocessar para sempre, mas ela fica visível na retaguarda:
            # loja que pagou e ninguém ligou é exatamente o que não pode passar
            # despercebido.
            event.processed_at = timezone.now()
            event.save(update_fields=["processed_at"])
            logger.warning("mercadopago_webhook_sem_dono topic=%s", topic)
            return

        before = subscription.state
        if topic == "subscription_preapproval":
            state = PREAPPROVAL_STATE.get(str(resource.get("status") or ""))
            if state:
                subscription.state = state
                subscription.canceled_at = (timezone.now()
                                            if state == Subscription.State.CANCELED else None)
        elif topic == "subscription_authorized_payment":
            if str(resource.get("status") or "") == "processed":
                subscription.state = Subscription.State.ACTIVE
                period = resource.get("next_payment_date") or resource.get("payment_date")
                if period:
                    parsed = timezone.datetime.fromisoformat(str(period).replace("Z", "+00:00"))
                    subscription.current_period_end = parsed
            else:
                # Cobrança que não passou. Quem decide o bloqueio é o
                # preapproval; aqui só registramos para não inventar estado.
                pass
        elif topic == "payment":
            if str(resource.get("status") or "") == "approved":
                # Um ciclo comprado. Conta a partir do fim do período atual,
                # não de hoje: quem paga o Pix adiantado não perde os dias que
                # ainda tinha. E provedor passa a ser Mercado Pago, porque é
                # ele quem confirmou - 'manual' era para o Pix conferido à mão,
                # e este não é conferido à mão.
                agora = timezone.now()
                base = subscription.current_period_end
                if base is None or base < agora:
                    base = agora
                subscription.current_period_end = base + ONE_OFF_CYCLE
                subscription.state = Subscription.State.ACTIVE
                subscription.canceled_at = None
                subscription.provider = Subscription.Provider.MERCADOPAGO

        subscription.save()
        event.subscription = subscription
        event.state_before = before
        event.state_after = subscription.state
        event.processed_at = timezone.now()
        event.save(update_fields=["subscription", "state_before", "state_after", "processed_at"])
        logger.warning("mercadopago_webhook topic=%s de=%s para=%s", topic, before,
                       subscription.state)
