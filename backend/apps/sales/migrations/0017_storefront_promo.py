import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0016_sale_removal"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="StorefrontPromo",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("enabled", models.BooleanField(default=False)),
                ("layout", models.CharField(choices=[("bar", "Barra discreta"),
                                                     ("card", "Card em destaque")],
                                            default="bar", max_length=8)),
                ("trigger", models.CharField(choices=[("load", "Assim que a página abre"),
                                                      ("delay", "Depois de alguns segundos"),
                                                      ("cart", "Só no carrinho")],
                                             default="load", max_length=8)),
                ("delay_seconds", models.PositiveSmallIntegerField(
                    default=5, validators=[django.core.validators.MaxValueValidator(60)])),
                ("headline", models.CharField(blank=True, default="", max_length=90)),
                ("body", models.CharField(blank=True, default="", max_length=160)),
                ("cta", models.CharField(blank=True, default="", max_length=30)),
                ("accent", models.CharField(default="#6A3DF0", max_length=7, validators=[
                    django.core.validators.RegexValidator(
                        "^#[0-9a-fA-F]{6}$", "Use uma cor hexadecimal, como #6A3DF0.")])),
                ("frequency_days", models.PositiveSmallIntegerField(
                    default=7, validators=[django.core.validators.MaxValueValidator(90)])),
                ("show_cart_value", models.BooleanField(default=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                related_name="storefront_promo",
                                                to="tenants.tenant")),
                ("updated_by", models.ForeignKey(blank=True, null=True,
                                                 on_delete=django.db.models.deletion.PROTECT,
                                                 related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "Convite na vitrine"},
        ),
    ]
