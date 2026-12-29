"""Configuração por ambiente sem credenciais no repositório."""
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    return os.getenv(name, "1" if default else "0").lower() in ("1", "yes", "true", "on")


DEBUG = env_bool("DJANGO_DEBUG")
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "local-development-only-not-for-deployment"
    else:
        raise RuntimeError("Configure DJANGO_SECRET_KEY")

ALLOWED_HOSTS = [v.strip() for v in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if v.strip()]
CSRF_TRUSTED_ORIGINS = [v.strip() for v in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if v.strip()]

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "apps.core.apps.CoreConfig", "apps.tenants.apps.TenantsConfig",
    "apps.margin.apps.MarginConfig",
    "apps.costs.apps.CostsConfig",
    "apps.catalog.apps.CatalogConfig",
    "apps.nuvemshop.apps.NuvemshopConfig",
    "apps.participants.apps.ParticipantsConfig",
    "apps.customers.apps.CustomersConfig",
    "apps.campaigns.apps.CampaignsConfig",
    "apps.wallets.apps.WalletsConfig",
    "apps.sales.apps.SalesConfig",
    "apps.points.apps.PointsConfig",
    "apps.billing.apps.BillingConfig",
    "apps.operator.apps.OperatorConfig",
    "apps.channels.apps.ChannelsConfig",
    "apps.loyalty.apps.LoyaltyConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [],
    "APP_DIRS": True, "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]}}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

url = os.getenv("DATABASE_URL", "")
if url:
    parsed = urlparse(url)
    if parsed.scheme == "sqlite":
        name = ":memory:" if parsed.path in ("/:memory:", ":memory:") else parsed.path
        DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": name}}
    elif parsed.scheme in ("postgres", "postgresql"):
        DATABASES = {"default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": parsed.path.lstrip("/"), "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "", "PORT": parsed.port or 5432,
            "CONN_MAX_AGE": 60,
        }}
    else:
        raise RuntimeError("DATABASE_URL precisa ser sqlite ou postgresql")
elif os.getenv("DB_HOST"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "vidalys_fideliza"),
        "USER": os.getenv("DB_USER", "vidalys"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.environ["DB_HOST"], "PORT": os.getenv("DB_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }}
elif DEBUG:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "local.sqlite3"}}
else:
    raise RuntimeError("Configure DB_HOST ou DATABASE_URL (PostgreSQL na homologação)")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "UTC"
USE_TZ = True
USE_I18N = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_RATES": {"orders_ingest": "60/min"},
}
# Somente use com proxy que substitua X-Forwarded-Proto e sem acesso externo direto à API.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT")
SESSION_COOKIE_SECURE = not DEBUG and SECURE_SSL_REDIRECT
CSRF_COOKIE_SECURE = not DEBUG and SECURE_SSL_REDIRECT
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
CELERY_RESULT_BACKEND = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_TASK_IGNORE_RESULT = True
# Worker único na homologação: não reservar quatro tarefas adiantadas.
# Ajuda a manter a fila responsiva se houver processamento mais demorado.
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
# Agendamentos do Celery Beat no horario de Brasilia (dados continuam em UTC).
# tzdata ja e dependencia obrigatoria no uv.lock.
CELERY_TIMEZONE = "America/Sao_Paulo"
CELERY_ENABLE_UTC = True


# Limitação de tentativas de login compartilhada entre workers em homologação/produção.
# O Redis do Compose não expõe portas externas.
REDIS_URL = os.getenv("REDIS_URL", "")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
# Em desenvolvimento sem Redis, Django usa cache local em memória.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
SESSION_SAVE_EVERY_REQUEST = False

# Estas duas NÃO são o interruptor do clube, apesar do que o nome sugere.
# Quem decide para uma loja com clube é a política central em
# apps/sales/policy.py: points.services._enabled() consulta has_club() antes
# e só cai aqui para loja SEM CounterPilot, que é o motor antigo.
#
# Ou seja: estar em False não impede o clube de creditar, e ligá-las não
# libera nada para quem tem clube. O comentário anterior dizia "pontos só
# podem ser movimentados em testes isolados", o que levou pelo menos um
# leitor (eu) a concluir que a loja de teste não deveria estar pontuando -
# enquanto pontuava normalmente.
FIDELIZA_POINTS_WRITES_ENABLED = False
FIDELIZA_LEDGER_WRITES_ENABLED = False

# PR20: SEM adaptador PSP autorizado, execução financeira somente sob
# override_settings em testes de domínio (não há env que ligue isso).
FIDELIZA_LOYALTY_FINANCIAL_EXECUTION_ENABLED = False
FIDELIZA_TRUSTED_PAYMENT_ADAPTERS = frozenset()
FIDELIZA_ENVIRONMENT = os.getenv("FIDELIZA_ENVIRONMENT", "unconfigured")
# PR26: recording a PSP/cash attestation also remains OFF in real runtime.
# Only isolated tests may override this explicit hardcoded gate.
FIDELIZA_PAYMENT_PROOF_RECORDING_ENABLED = False
# No documented binding of Admin API coupon codes to a checkout identity.
# Mandatory commercial gates: no environment override can claim verification.
FIDELIZA_CHECKOUT_OWNER_ENFORCEMENT_VERIFIED = False
# Until order-item IDs, quantities, discounts and freight are reconciled
# against the signed Nuvemshop order snapshot, costs cannot authorize money.
FIDELIZA_ORDER_LINE_COST_BINDING_VERIFIED = False
# Real Pagar.me recipient fee reconciliation is NOT approved by QA-only tests.
FIDELIZA_PSP_FEE_RECONCILIATION_VERIFIED = False
FIDELIZA_CHECKOUT_ALLOWED_ORIGINS = tuple(
    part.strip() for part in
    os.getenv("FIDELIZA_CHECKOUT_ALLOWED_ORIGINS", "").split(",")
    if part.strip().startswith("https://") and "*" not in part
)
FIDELIZA_PREISSUE_OWNERSHIP_CHECK_ENABLED = False
FIDELIZA_LOYALTY_ENGAGEMENT_SCAN_ENABLED = False

# Agendamentos somente para elegibilidade, sem mensagens ou créditos por padrão.
# Requer processo Celery Beat em ambiente homologado (não ativado por aqui).
from celery.schedules import crontab
CELERY_BEAT_SCHEDULE = {
    "loyalty-birthdays-daily": {
        "task": "loyalty.scan_verified_birthdays",
        "schedule": crontab(hour=9, minute=0),
    },
    "loyalty-winback-candidates-daily": {
        "task": "loyalty.scan_winback",
        "schedule": crontab(hour=9, minute=15),
    },
    "loyalty-release-due-grants-hourly": {
        "task": "loyalty.release_due_grants",
        "schedule": crontab(minute=0),
    },
    "loyalty-reconcile-refunds-half-hourly": {
        "task": "loyalty.reconcile_verified_refunds",
        "schedule": crontab(minute="*/30"),
    },
    # Piloto de balcão: libera carências vencidas e avisa saldo liberado/vencendo.
    # No-op para lojas fora do piloto (homologação + lista + ativado pelo dono).
    "sales-pilot-wallet-scan-hourly": {
        "task": "sales.pilot_wallet_scan",
        "schedule": crontab(minute=20),
    },
    # Vencimento dos pontos: escreve no ledger o que a validade já tirava do saldo.
    # De madrugada, fora de qualquer pico, e idempotente - repetir não baixa duas vezes.
    "points-expire-due-lots-daily": {
        "task": "points.expire_due_lots",
        "schedule": crontab(hour=4, minute=40),
    },
    # Resumo mensal do lojista: o que o clube devolveu nos últimos 30 dias.
    # Dia 1, fora do pico; a própria tarefa não repete no mesmo mês.
    "sales-club-monthly-summary": {
        "task": "sales.club_monthly_summary",
        "schedule": crontab(day_of_month=1, hour=12, minute=37),
    },
    # Cupons do clube no site: roda no worker Nuvemshop (token OAuth), depois da liberação.
    "sales-online-coupon-refresh-hourly": {
        "task": "sales.online_coupon_refresh",
        "schedule": crontab(minute=15),
        "options": {"queue": "nuvemshop"},
    },
    # PR26: must run on dedicated Nuvemshop OAuth worker, never generic SMTP.
    # Without Celery Beat deployment this schedule is inert.
    "nuvemshop-revoke-expired-hourly": {
        "task": "nuvemshop.revoke_expired_coupons",
        "schedule": crontab(minute=10),
        "options": {"queue": "nuvemshop"},
    },
}

# Registro público desativado até a homologação do fluxo de dados pessoais.
# Freio de emergência do provedor, não interruptor de produto: ligado por padrão.
# Quem decide se a adesão abre é cada loja (apps/participants/signup_gate.py).
FIDELIZA_PUBLIC_SIGNUP_ENABLED = env_bool("FIDELIZA_PUBLIC_SIGNUP_ENABLED", True)

# Programa independente: ativar somente após homologar adesão manual e duplicidades.
FIDELIZA_STANDALONE_MEMBERSHIP_ENABLED = env_bool(
    "FIDELIZA_STANDALONE_MEMBERSHIP_ENABLED", False
)

# Leitura de clientes somente após reautorização da loja e liberação explícita.
FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED = env_bool(
    "FIDELIZA_NUVEMSHOP_CUSTOMERS_PREVIEW_ENABLED", False
)

# Consulta de pedidos só para auditoria, nunca para conceder saldo.
FIDELIZA_NUVEMSHOP_ORDERS_PREVIEW_ENABLED = env_bool(
    "FIDELIZA_NUVEMSHOP_ORDERS_PREVIEW_ENABLED", False
)

# Recepção de eventos autenticados somente no piloto, sem crédito de saldo.
FIDELIZA_NUVEMSHOP_ORDER_WEBHOOKS_ENABLED = env_bool(
    "FIDELIZA_NUVEMSHOP_ORDER_WEBHOOKS_ENABLED", False
)
# PR25: a autorização de escopo e o envio HTTP de cupons são dois gates
# separados; jamais inferir habilitação pela mera instalação de um app.
FIDELIZA_NUVEMSHOP_COUPON_OUTBOUND_ENABLED = env_bool(
    "FIDELIZA_NUVEMSHOP_COUPON_OUTBOUND_ENABLED", False
)
FIDELIZA_NUVEMSHOP_ORDER_RECHECK_ENABLED = env_bool(
    "FIDELIZA_NUVEMSHOP_ORDER_RECHECK_ENABLED", False
)

# Manual approval of verified participants; NO cashback/ledger activation.
FIDELIZA_PARTICIPANT_APPROVAL_ENABLED = env_bool(
    "FIDELIZA_PARTICIPANT_APPROVAL_ENABLED", False
)

# Após consentimento e confirmação do e-mail, vínculo automático só se a
# conta exata for encontrada na própria loja Nuvemshop. Não concede cashback.
# OFF até validação do OAuth read_customers, envio SMTP e LGPD no piloto.
FIDELIZA_AUTO_CUSTOMER_LINK_ENABLED = env_bool(
    "FIDELIZA_AUTO_CUSTOMER_LINK_ENABLED", False
)


# Contrato SMTP compatível com Mérito/QueroLink, isolado por aplicação no Coolify.
# Desabilitado até que remetente Vidalys e credenciais sejam validados.
# Sem e-mail a cliente não recebe o código e não entra no clube: ligado por padrão.
FIDELIZA_EMAIL_DELIVERY_ENABLED = env_bool("FIDELIZA_EMAIL_DELIVERY_ENABLED", True)
FIDELIZA_PUBLIC_BASE_URL = os.getenv("FIDELIZA_PUBLIC_BASE_URL", "").strip()
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
# Containers sem SMTP recebem EMAIL_PORT vazio por isolamento do Coolify.
EMAIL_PORT = int(os.getenv("EMAIL_PORT") or "587")
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "").strip()
SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL).strip()

# Cadastro publico de LOJISTAS; independente da adesao dos clientes dos programas.
# OFF ate SMTP do worker validado, politica de privacidade e homologacao do fluxo.
FIDELIZA_MERCHANT_SIGNUP_ENABLED = env_bool("FIDELIZA_MERCHANT_SIGNUP_ENABLED", False)

# Assinatura por cartão (Mercado Pago). Credencial da PLATAFORMA, nunca do
# lojista. Vazio = a tela de assinatura só oferece Pix conferido à mão.
FIDELIZA_MERCADOPAGO_ACCESS_TOKEN = os.environ.get("FIDELIZA_MERCADOPAGO_ACCESS_TOKEN", "")
FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET = os.environ.get("FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET", "")
# Base https usada nos back_url do checkout.
FIDELIZA_SITE_URL = os.environ.get("FIDELIZA_SITE_URL", "")
