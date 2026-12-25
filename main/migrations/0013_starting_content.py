from django.db import migrations

# What the website showed before this became editable on the dashboard
CATEGORIES = [
    ('wedding', 'Wedding Cakes'),
    ('birthday', 'Birthday Cakes'),
    ('kids', 'Kids Cakes'),
    ('custom', 'Custom Designs'),
    ('cupcakes', 'Cupcakes'),
    ('party_packs', 'Party Packs'),
    ('muffins', 'Muffins'),
    ('scones', 'Scones'),
    ('balloons', 'Balloon Garlands'),
    ('specials', 'Specials'),
]

FAQS = [
    ('How do I place a custom order?',
     'You can use our Order page or contact us directly via WhatsApp with your custom request.'),
    ('What payment methods do you accept?',
     'We currently accept EFT (Electronic Funds Transfer) and cash. Card payments will be available soon — stay tuned!'),
    ('How far in advance should I place my order?',
     "For custom cakes, 3–5 days' notice is ideal. For cupcakes or cookies, 1–2 days is usually enough."),
    ('How do I confirm my order?',
     "Once we receive your order details, we'll send a confirmation via WhatsApp or email. Orders are only confirmed after at least 50% payment (for EFT payments)."),
    ('What flavors do you offer?',
     'We bake classics like vanilla, chocolate, red velvet, lemon, caramel, and carrot. Custom flavors can be arranged too!'),
    ('Can I send a cake as a gift to someone else?',
     "Definitely! Just provide their name, address, and phone number, and we'll handle the sweet surprise."),
    ('What happens if I need to cancel my order?',
     'You can cancel up to 24 hours before pickup or delivery. Custom orders may not be refundable once baking has started.'),
    ('Can I pick up my order instead of delivery?',
     "Absolutely! Pickup is available in Tsomo. We'll confirm the time and address once your order is placed."),
    ('Do you make custom cakes or designs?',
     'Yes! We love bringing your ideas to life. Just share your theme or inspiration when placing your order.'),
]


def fill(apps, schema_editor):
    Category = apps.get_model('main', 'Category')
    FAQ = apps.get_model('main', 'FAQ')
    Category.objects.bulk_create([Category(key=k, name=n, order=i) for i, (k, n) in enumerate(CATEGORIES)])
    FAQ.objects.bulk_create([FAQ(question=q, answer=a, order=i) for i, (q, a) in enumerate(FAQS)])


class Migration(migrations.Migration):

    dependencies = [
        ('main', '0012_editable_content'),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
