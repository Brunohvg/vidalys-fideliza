"""O que o lojista escolhe que aparece na vitrine dele.

Nasce DESLIGADO. Vitrine é a loja da pessoa, e ninguém põe coisa na loja dos
outros sem a pessoa ligar.

Sobre popup, que é o que foi pedido: existe `card`, mas ele nunca cobre a tela
no celular — vira barra no rodapé. Não é preciosismo de design: o Google penaliza
interstitial intrusivo no mobile, e essa penalidade bate no site inteiro da loja,
não só no clube. Perder posição no buscador para ganhar um membro é um mau negócio
que o lojista só descobriria meses depois.

Todo texto aqui é escrito pelo lojista e vai para a vitrine dele. O renderizador
usa textContent, nunca innerHTML, e a cor é validada contra hexadecimal puro:
este modelo não pode virar um jeito de injetar HTML ou CSS na loja.
"""
from django.conf import settings
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models

HEX = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use uma cor hexadecimal, como #6A3DF0.")


class StorefrontPromo(models.Model):
    class Layout(models.TextChoices):
        BAR = "bar", "Barra discreta"
        CARD = "card", "Card em destaque"

    class Trigger(models.TextChoices):
        LOAD = "load", "Assim que a página abre"
        DELAY = "delay", "Depois de alguns segundos"
        CART = "cart", "Só no carrinho"

    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE,
                                  related_name="storefront_promo")
    enabled = models.BooleanField(default=False)
    layout = models.CharField(max_length=8, choices=Layout.choices, default=Layout.BAR)
    trigger = models.CharField(max_length=8, choices=Trigger.choices, default=Trigger.LOAD)
    delay_seconds = models.PositiveSmallIntegerField(default=5, validators=[MaxValueValidator(60)])
    headline = models.CharField(max_length=90, blank=True, default="")
    body = models.CharField(max_length=160, blank=True, default="")
    cta = models.CharField(max_length=30, blank=True, default="")
    accent = models.CharField(max_length=7, default="#6A3DF0", validators=[HEX])
    # Quantos dias esperar antes de mostrar de novo para o mesmo navegador.
    # 0 mostra sempre, e é a escolha que mais irrita; o padrão é uma semana.
    frequency_days = models.PositiveSmallIntegerField(default=7, validators=[MaxValueValidator(90)])
    # Mostrar quanto ESTE carrinho renderia, em vez de uma promessa genérica.
    show_cart_value = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Convite na vitrine"


DEFAULTS = {
    "enabled": False, "layout": StorefrontPromo.Layout.BAR,
    "trigger": StorefrontPromo.Trigger.LOAD, "delay_seconds": 5,
    "headline": "", "body": "", "cta": "", "accent": "#6A3DF0",
    "frequency_days": 7, "show_cart_value": True,
}
