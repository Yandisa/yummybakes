import json

from django.test import TestCase, override_settings

from .models import GalleryImage, MenuItem, SeasonalOffer

SIMPLE_STATIC = override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')


def add_photo(category, name):
    # bulk_create skips save(), which would try to open the image file
    GalleryImage.objects.bulk_create([GalleryImage(title=name, category=category, image=f'gallery/{name}.jpg')])


@SIMPLE_STATIC
class HomePageTests(TestCase):
    def test_empty_site_still_loads(self):
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_categories_are_ordered_and_show_no_prices(self):
        for category in ('kids', 'custom', 'birthday', 'wedding', 'cupcakes'):
            add_photo(category, category)
        MenuItem.objects.bulk_create([
            MenuItem(name='Big', description='', price=8431, category='birthday'),
            MenuItem(name='Small', description='', price=7431, category='birthday'),
        ])
        response = self.client.get('/')
        self.assertEqual([c['key'] for c in response.context['category_cards']], ['wedding', 'birthday', 'kids', 'custom'])
        for page in ('/', '/menu/', '/menu/birthday/'):
            self.assertNotRegex(self.client.get(page).content.decode(), r'From R|8431|7431')

    def test_unknown_page_is_a_404(self):
        self.assertContains(self.client.get('/nope/'), 'Page Not Found', status_code=404)

    def test_menu_counts_designs(self):
        add_photo('kids', 'one')
        add_photo('kids', 'two')
        self.assertContains(self.client.get('/menu/'), '2 designs')

    def test_offer_shows_only_when_active(self):
        offer = SeasonalOffer.objects.create(title='Valentine heart cake')
        self.assertNotContains(self.client.get('/'), 'Valentine heart cake')
        offer.is_active = True
        offer.save()
        self.assertContains(self.client.get('/'), 'Valentine heart cake')


@SIMPLE_STATIC
class InstallableAppTests(TestCase):
    def test_manifest(self):
        response = self.client.get('/manifest.webmanifest')
        self.assertEqual(response['Content-Type'], 'application/manifest+json')
        data = json.loads(response.content)
        self.assertEqual(data['display'], 'standalone')
        self.assertTrue({'192x192', '512x512'} <= {icon['sizes'] for icon in data['icons']})

    def test_service_worker_is_not_cached(self):
        response = self.client.get('/sw.js')
        self.assertEqual(response['Content-Type'], 'application/javascript')
        self.assertEqual(response['Cache-Control'], 'no-cache')

    def test_popup_does_not_interrupt_forms(self):
        self.assertContains(self.client.get('/'), 'data-auto="true"')
        self.assertContains(self.client.get('/order/'), 'data-auto="false"')
        self.assertContains(self.client.get('/contact/'), 'data-auto="false"')
