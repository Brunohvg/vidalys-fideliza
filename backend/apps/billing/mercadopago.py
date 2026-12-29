"""Assinatura da plataforma no Mercado Pago.

Espelha a integração que já roda no Vidalys Flow, inclusive as defesas que ela
tem e que valem a pena repetir:

  - corpo de resposta do provedor NUNCA vai para a tela nem para o log: pode
    conter dado pessoal do pagador;
  - o `init_point` devolvido é conferido antes de virar link: só host do
    Mercado Pago, só https;
  - identificador vindo de fora é validado antes de entrar em URL;
  - a assinatura do webhook é verificada por HMAC antes de qualquer leitura.

O que NÃO é copiado do Flow: a aplicação. Cada produto tem a sua, porque a URL
de webhook é configurada por aplicação — o Flow não manda `notification_url` em
nenhuma chamada, e se os dois compartilhassem a app, evento de assinatura do
Fideliza chegaria no endpoint do Flow e seria descartado em silêncio. O lojista
descobriria no dia em que pagasse e continuasse bloqueado.

Este módulo é credencial da PLATAFORMA. Nada aqui usa credencial de lojista.
"""
import hashlib
import hmac
import json
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

API_URL = "https://api.mercadopago.com"
TIMEOUT = 20
MAX_BODY = 1_000_001


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Nunca levar o Bearer da plataforma para outro host.
        return None


class MercadoPagoError(RuntimeError):
    """Mensagem já pronta para mostrar a uma pessoa, sem nada do provedor dentro."""


def _token():
    token = (getattr(settings, "FIDELIZA_MERCADOPAGO_ACCESS_TOKEN", "") or "").strip()
    if not token:
        raise MercadoPagoError("A cobrança por cartão ainda não está configurada.")
    return token


def configured():
    """Cartão só é oferecido com token E segredo do webhook no ambiente.

    Exigir os dois parece exagero e não é. Com token e sem segredo, a tela
    ofereceria cartão, a loja pagaria, o Mercado Pago avisaria — e a
    verificação de assinatura recusaria o aviso, porque segredo em branco não
    aceita nada (de propósito). A loja ficaria bloqueada tendo pago, sem erro
    em lugar nenhum.

    É um estado alcançável de verdade: basta colar uma variável e esquecer a
    outra. Então meia configuração vale como nenhuma, e o lojista segue no Pix
    conferido à mão, que funciona.
    """
    token = (getattr(settings, "FIDELIZA_MERCADOPAGO_ACCESS_TOKEN", "") or "").strip()
    secret = (getattr(settings, "FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET", "") or "").strip()
    return bool(token and secret)


def _request(method, path, *, payload=None, params=None, timeout=None, opener=None):
    """Chamada à API, pela biblioteca padrão.

    Este projeto não usa cliente HTTP de terceiros em lugar nenhum — o cliente
    da Nuvemshop também é urllib. Mantido assim de propósito: uma dependência a
    menos é uma superfície a menos, e o Flow usar `requests` não é motivo para
    trazer `requests` para cá.
    """
    url = f"{API_URL}{path}"
    if params:
        url = f"{url}?{urlencode(params)}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=body, method=method, headers={
        "Authorization": f"Bearer {_token()}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    transport = opener or build_opener(_NoRedirect())
    try:
        with transport.open(request, timeout=timeout or TIMEOUT) as response:
            raw = response.read(MAX_BODY)
    except HTTPError as exc:
        # Sem o corpo da resposta: ele pode trazer dado do pagador.
        raise MercadoPagoError(
            f"O Mercado Pago recusou a operação (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise MercadoPagoError("Não foi possível falar com o Mercado Pago.") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise MercadoPagoError("Resposta inválida do Mercado Pago.") from exc


def _site_url():
    url = (getattr(settings, "FIDELIZA_SITE_URL", "") or "").rstrip("/")
    if not url.startswith("https://"):
        raise MercadoPagoError("Configure FIDELIZA_SITE_URL com https antes de cobrar.")
    return url


def _safe_id(value, label):
    value = str(value or "").strip()
    if not value or len(value) > 100 or not value.replace("-", "").isalnum():
        raise MercadoPagoError(f"{label} inválido.")
    return value


def plan_payload(plan):
    """O plano como o Mercado Pago entende: valor mensal, em reais."""
    if not plan.price_cents:
        raise MercadoPagoError("Defina um preço maior que zero antes de publicar o plano.")
    return {
        "reason": f"Vidalys Fideliza — {plan.name}"[:120],
        "auto_recurring": {
            "frequency": 1,
            "frequency_type": "months",
            "transaction_amount": float(Decimal(plan.price_cents) / Decimal("100")),
            "currency_id": "BRL",
        },
        "payment_methods_allowed": {
            "payment_types": [{"id": "credit_card"}, {"id": "debit_card"}],
        },
        "back_url": f"{_site_url()}/app/assinatura",
    }


def publish_plan(plan):
    """Cria ou atualiza o plano no Mercado Pago e guarda o id devolvido."""
    payload = plan_payload(plan)
    if plan.mercadopago_plan_id:
        result = _request("PUT", f"/preapproval_plan/{_safe_id(plan.mercadopago_plan_id, 'Plano')}",
                          payload=payload)
    else:
        result = _request("POST", "/preapproval_plan", payload=payload)
    plan_id = str(result.get("id") or "")
    if not plan_id:
        raise MercadoPagoError("O Mercado Pago não devolveu o id do plano.")
    plan.mercadopago_plan_id = plan_id
    # Guardar COM QUE preço foi publicado é o que deixa a divergência visível
    # depois, quando alguém mudar o preço aqui e esquecer de republicar.
    plan.mercadopago_price_cents = plan.price_cents
    plan.save(update_fields=["mercadopago_plan_id", "mercadopago_price_cents"])
    return plan_id


def _trusted_checkout(url):
    """Só devolve link que é mesmo do Mercado Pago, por https."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    trusted = (host == "mercadopago.com" or host.endswith(".mercadopago.com")
               or host == "mercadopago.com.br" or host.endswith(".mercadopago.com.br"))
    if parsed.scheme != "https" or not trusted:
        raise MercadoPagoError("O Mercado Pago não devolveu um checkout reconhecido.")
    return url


def subscribe_link(plan):
    """O link que o lojista abre para assinar. O cartão nunca passa por nós.

    Substituiu uma versão que chamava `POST /preapproval` esperando receber um
    link. Não é assim: aquele caminho é o da API, e exige o `card_token_id` do
    pagador — ou seja, o cartão digitado na NOSSA página, com a tokenização e a
    superfície de PCI que vêm junto. Sem o token ele devolve
    `400 card_token_id is required`, que foi exatamente o que o primeiro teste
    contra a API real recebeu.

    O link certo é o do próprio plano publicado: o lojista contrata no checkout
    do Mercado Pago e a assinatura nasce lá. O preço disso é não termos onde
    carimbar uma referência nossa — quem resolve isso é o `SubscriptionIntent`.
    """
    if not plan.mercadopago_plan_id:
        raise MercadoPagoError("Este plano ainda não foi publicado no Mercado Pago.")
    data = _request("GET", f"/preapproval_plan/{quote(_safe_id(plan.mercadopago_plan_id, 'Plano'), safe='')}")
    if str(data.get("status") or "") != "active":
        raise MercadoPagoError("Este plano não está ativo no Mercado Pago.")
    return _trusted_checkout(str(data.get("init_point") or ""))


# Pix e boleto não existem como débito recorrente: o Mercado Pago só renova
# sozinho no cartão, via preapproval. Então aqui o modelo é outro — um
# pagamento avulso que compra um ciclo. Quem paga por Pix volta a pagar no mês
# seguinte, e a tela precisa dizer isso com todas as letras.
ONE_OFF_METHODS = {
    "pix": {"id": "pix", "label": "Pix", "excluded": ["credit_card", "debit_card", "ticket"]},
    "boleto": {"id": "bolbradesco", "label": "Boleto", "excluded": ["credit_card", "debit_card"]},
}

# Como a referência do pagamento aponta de volta para a loja. Vai no campo
# external_reference da preferência e volta na API do pagamento - nunca lida do
# corpo do aviso, que é de quem souber o id.
ONE_OFF_PREFIX = "vf-assinatura"


def one_off_reference(tenant_id):
    return f"{ONE_OFF_PREFIX}:{tenant_id}"


def tenant_from_reference(reference):
    """O id da loja dentro da referência, ou None se não for uma das nossas."""
    reference = str(reference or "")
    if not reference.startswith(ONE_OFF_PREFIX + ":"):
        return None
    return reference.split(":", 1)[1].strip() or None


def one_off_link(plan, *, method, tenant_id):
    """Checkout de um ciclo por Pix ou boleto. Devolve o link e o que dizer dele.

    Não cria assinatura no Mercado Pago, de propósito: assinatura lá é cartão.
    O que nasce aqui é uma cobrança única; quem transforma pagamento em período
    pago é o aviso de `payment`, conferido contra a API.
    """
    escolha = ONE_OFF_METHODS.get(str(method or ""))
    if escolha is None:
        raise MercadoPagoError("Meio de pagamento desconhecido.")
    if not plan.price_cents:
        raise MercadoPagoError("Defina um preço maior que zero antes de cobrar.")
    site = _site_url()
    payload = {
        "items": [{
            "title": f"Vidalys Fideliza — {plan.name} (1 mês)"[:250],
            "quantity": 1,
            "currency_id": "BRL",
            "unit_price": float(Decimal(plan.price_cents) / Decimal("100")),
        }],
        "external_reference": one_off_reference(tenant_id),
        "notification_url": f"{site}/api/v1/billing/mercadopago/webhook/",
        "back_urls": {"success": f"{site}/app/assinatura",
                      "pending": f"{site}/app/assinatura",
                      "failure": f"{site}/app/assinatura"},
        "auto_return": "approved",
        "payment_methods": {
            "excluded_payment_types": [{"id": t} for t in escolha["excluded"]],
            "installments": 1,
        },
    }
    data = _request("POST", "/checkout/preferences", payload=payload)
    return _trusted_checkout(str(data.get("init_point") or ""))


def fetch_payment(payment_id):
    return _request("GET", f"/v1/payments/{quote(_safe_id(payment_id, 'Pagamento'), safe='')}")


def fetch_preapproval(preapproval_id):
    return _request("GET", f"/preapproval/{quote(_safe_id(preapproval_id, 'Assinatura'), safe='')}")


def fetch_authorized_payment(invoice_id):
    return _request("GET",
                    f"/authorized_payments/{quote(_safe_id(invoice_id, 'Cobrança'), safe='')}")


def search_authorized_payments(preapproval_id, *, limit=10):
    preapproval_id = _safe_id(preapproval_id, "Assinatura")
    payload = _request("GET", "/authorized_payments/search",
                       params={"preapproval_id": preapproval_id, "offset": 0,
                               "limit": max(1, min(int(limit), 20))},
                       timeout=5)
    results = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(results, list):
        return []
    # O Mercado Pago já filtra, mas conferir de novo é barato e evita processar
    # cobrança de outra assinatura por engano.
    return [item for item in results if isinstance(item, dict)
            and str(item.get("preapproval_id") or "") == preapproval_id]


def verify_signature(*, body, headers):
    """HMAC do cabeçalho x-signature. Sem segredo configurado, nada passa."""
    secret = (getattr(settings, "FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET", "") or "").strip()
    if not secret:
        return False
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    resource_id = str(data.get("id") or "")
    lowered = {str(k).lower(): str(v) for k, v in headers.items()}
    parts = dict(item.strip().split("=", 1)
                 for item in lowered.get("x-signature", "").split(",") if "=" in item)
    request_id = lowered.get("x-request-id", "")
    timestamp, received = parts.get("ts", ""), parts.get("v1", "")
    if not (resource_id and request_id and timestamp and received):
        return False
    manifest = f"id:{resource_id};request-id:{request_id};ts:{timestamp};"
    expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received)


def fetch_resource(topic, resource_id):
    if topic == "subscription_preapproval":
        return fetch_preapproval(resource_id)
    if topic == "subscription_authorized_payment":
        return fetch_authorized_payment(resource_id)
    if topic == "payment":
        return fetch_payment(resource_id)
    return None
