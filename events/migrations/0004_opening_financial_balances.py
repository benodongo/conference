from django.db import migrations


def opening_balances(apps, schema_editor):
    Invoice = apps.get_model("events", "Invoice")
    Entry = apps.get_model("events", "PaymentEntry")
    for invoice in Invoice.objects.using(schema_editor.connection.alias).all().iterator():
        invoice.subtotal = invoice.amount
        if invoice.status == "paid":
            invoice.paid_amount = invoice.amount
            if invoice.amount > 0:
                Entry.objects.using(schema_editor.connection.alias).create(
                    invoice_id=invoice.pk, actor_id=invoice.owner_id,
                    kind="payment", amount=invoice.amount, note="Opening balance from initial prototype",
                )
        invoice.save(using=schema_editor.connection.alias, update_fields=["subtotal", "paid_amount"])


class Migration(migrations.Migration):
    dependencies = [("events", "0003_attachment_delivery_exhibitor_lead_and_more")]
    operations = [migrations.RunPython(opening_balances, migrations.RunPython.noop)]
