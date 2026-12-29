from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("billing", "0003_plan_mercadopago")]

    operations = [
        migrations.AddField(
            model_name="plan",
            name="mercadopago_price_cents",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
