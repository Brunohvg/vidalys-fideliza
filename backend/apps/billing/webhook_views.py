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

from django.db import transaction
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import mercadopago
from .models import BillingEvent, Subscription

logger = logging.getLogger(__name__)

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

    @transaction.atomic
    def _apply(self, event, topic, resource):
        reference = str(resource.get("external_reference") or "")
        subscription = (Subscription.objects.select_for_update()
                        .filter(provider=Subscription.Provider.MERCADOPAGO,
                                external_reference=reference).first() if reference else None)
        if subscription is None:
            # Assinatura que não é nossa, ou referência que não bate. Marcamos
            # como processado para não ficar reprocessando para sempre.
            event.processed_at = timezone.now()
            event.save(update_fields=["processed_at"])
            logger.warning("mercadopago_webhook_sem_assinatura ref=%s", bool(reference))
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

        subscription.save()
        event.subscription = subscription
        event.state_before = before
        event.state_after = subscription.state
        event.processed_at = timezone.now()
        event.save(update_fields=["subscription", "state_before", "state_after", "processed_at"])
        logger.warning("mercadopago_webhook topic=%s de=%s para=%s", topic, before,
                       subscription.state)
