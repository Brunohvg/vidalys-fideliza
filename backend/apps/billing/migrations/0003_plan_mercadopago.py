from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_seed_plans")]
    operations = [
        migrations.AddField(
            model_name="plan",
            name="mercadopago_plan_id",
            field=models.CharField(blank=True, default="", max_length=60),
        ),
    ]
