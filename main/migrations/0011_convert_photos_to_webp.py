from django.db import migrations

from main.images import convert_existing


def convert(apps, schema_editor):
    for model, field in (('GalleryImage', 'image'), ('MenuItem', 'image'), ('Order', 'reference_image'), ('SeasonalOffer', 'image')):
        convert_existing(apps.get_model('main', model), field)


class Migration(migrations.Migration):

    dependencies = [
        ('main', '0010_seasonaloffer'),
    ]

    operations = [
        migrations.RunPython(convert, migrations.RunPython.noop),
    ]
