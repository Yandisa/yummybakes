import io
import json
import tempfile
from datetime import date

from django.contrib.auth.models import Permission, User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .images import convert_existing
from .models import GalleryImage, MenuItem, Order, SeasonalOffer, Testimonial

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
        self.assertContains(self.client.get('/nope/'), 'Page not found', status_code=404)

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


def photo_file(name='cake.jpg', size=(40, 20), orientation=None):
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    data = io.BytesIO()
    Image.new('RGB', size, 'pink').save(data, 'JPEG', exif=exif)
    return SimpleUploadedFile(name, data.getvalue(), 'image/jpeg')


@SIMPLE_STATIC
@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])  # fast, tests only
class DashboardTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        self.owner = User.objects.create_superuser('owner', password='pw')
        self.order = Order.objects.create(name='Thandi', phone='073 123 4567', item='Vanilla cake', date=date(2030, 1, 5))
        self.review = Testimonial.objects.create(name='Lwazi', message='Lovely')

    def test_every_page_needs_a_staff_login(self):
        pages = ['', 'orders/', f'orders/{self.order.pk}/', 'photos/', 'photos/upload/', 'reviews/', 'offers/', 'prices/',
                 'orders/add/', f'orders/{self.order.pk}/edit/', f'orders/{self.order.pk}/delete/']
        for p in pages:
            self.assertRedirects(self.client.get('/dashboard/' + p), f'/accounts/login/?next=/dashboard/{p}', msg_prefix=p)
        self.client.force_login(User.objects.create_user('customer'))
        for p in pages:
            self.assertEqual(self.client.get('/dashboard/' + p).status_code, 403, p)
        self.client.force_login(self.owner)
        for p in pages:
            self.assertEqual(self.client.get('/dashboard/' + p).status_code, 200, p)

    def test_outsiders_cannot_change_or_delete(self):
        self.client.post(f'/dashboard/orders/{self.order.pk}/delete/')
        self.client.post(f'/dashboard/reviews/{self.review.pk}/toggle/', {'on': 1})
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())
        self.review.refresh_from_db()
        self.assertFalse(self.review.is_approved)

    def test_staff_only_get_the_sections_they_have_permission_for(self):
        helper = User.objects.create_user('helper', is_staff=True)
        helper.user_permissions.add(Permission.objects.get(codename='view_galleryimage'))
        self.client.force_login(helper)
        self.assertNotContains(self.client.get('/dashboard/'), 'Thandi')
        self.assertEqual(self.client.get('/dashboard/photos/').status_code, 200)
        for p in ('photos/upload/', 'orders/', f'orders/{self.order.pk}/edit/', 'reviews/'):
            self.assertEqual(self.client.get('/dashboard/' + p).status_code, 403, p)

    def test_login_opens_dashboard(self):
        response = self.client.post('/accounts/login/', {'username': 'owner', 'password': 'pw'})
        self.assertRedirects(response, '/dashboard/')

    def test_upload_several_photos_to_a_category(self):
        self.client.force_login(self.owner)
        response = self.client.post('/dashboard/photos/upload/', {'category': 'wedding', 'photos': [photo_file('a.jpg'), photo_file('b.jpg')]})
        self.assertRedirects(response, '/dashboard/photos/?category=wedding')
        self.assertEqual(list(GalleryImage.objects.values_list('title', 'category')), [('Wedding Cakes', 'wedding')] * 2)
        self.assertContains(self.client.get('/menu/wedding/'), '2 designs')

    def test_files_that_are_not_photos_are_refused(self):
        self.client.force_login(self.owner)
        bad = SimpleUploadedFile('notes.jpg', b'hello', 'image/jpeg')
        response = self.client.post('/dashboard/photos/upload/', {'category': 'wedding', 'photos': [photo_file(), bad]})
        self.assertContains(response, 'notes.jpg is not a photo we can use')
        self.assertFalse(GalleryImage.objects.exists())

    def test_sideways_phone_photos_are_turned_upright(self):
        photo = GalleryImage.objects.create(title='x', image=photo_file(size=(40, 20), orientation=6))
        with Image.open(photo.image.path) as saved:
            self.assertEqual(saved.size, (20, 40))

    def test_uploads_become_webp_and_are_served_as_webp(self):
        photo = GalleryImage.objects.create(title='x', image=photo_file(size=(3000, 1500)))
        self.assertTrue(photo.image.name.endswith('.webp'))
        with Image.open(photo.image.path) as saved:
            self.assertEqual((saved.format, saved.size), ('WEBP', (1200, 600)))
        response = self.client.get(photo.image.url)
        self.assertEqual(response['Content-Type'], 'image/webp')
        response.close()

    def test_existing_photos_are_converted_and_originals_kept(self):
        jpg = default_storage.save('gallery/old.jpg', photo_file(size=(900, 900)))
        broken = default_storage.save('gallery/broken.jpg', ContentFile(b'oops'))
        GalleryImage.objects.bulk_create([GalleryImage(title=n, image=n) for n in (jpg, broken, 'gallery/missing.jpg')])
        self.assertEqual(convert_existing(GalleryImage, 'image'), 1)
        self.assertEqual(GalleryImage.objects.get(title=jpg).image.name, 'gallery/old.webp')
        self.assertEqual(GalleryImage.objects.get(title=broken).image.name, broken)
        self.assertTrue(default_storage.exists(jpg))
        self.assertEqual(convert_existing(GalleryImage, 'image'), 0)

    def test_editing_a_photo_keeps_the_same_file(self):
        photo = GalleryImage.objects.create(title='Old', category='kids', image=photo_file())
        self.client.force_login(self.owner)
        self.client.post(f'/dashboard/photos/{photo.pk}/edit/', {'title': 'New', 'category': 'wedding'})
        before = photo.image.name
        photo.refresh_from_db()
        self.assertEqual((photo.title, photo.category, photo.image.name), ('New', 'wedding', before))

    def test_order_can_be_marked_done_found_and_deleted(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(f'/dashboard/orders/{self.order.pk}/'), 'https://wa.me/27731234567')
        self.client.post(f'/dashboard/orders/{self.order.pk}/toggle/', {'on': 1})
        self.assertNotContains(self.client.get('/dashboard/orders/'), 'Thandi')
        self.assertContains(self.client.get('/dashboard/orders/?q=vanilla'), 'Thandi')
        self.client.post(f'/dashboard/orders/{self.order.pk}/delete/')
        self.assertFalse(Order.objects.exists())

    def test_upcoming_orders_come_before_past_ones(self):
        Order.objects.create(name='Old', phone='1', item='x', date=date(2020, 1, 1))
        self.client.force_login(self.owner)
        names = [o.name for o in self.client.get('/dashboard/orders/').context['rows']]
        self.assertEqual(names, ['Thandi', 'Old'])

    def test_toggle_does_not_redirect_to_other_sites(self):
        self.client.force_login(self.owner)
        response = self.client.post(f'/dashboard/reviews/{self.review.pk}/toggle/', {'on': 1, 'next': 'https://evil.example/'})
        self.assertRedirects(response, '/dashboard/reviews/')
        self.assertContains(self.client.get('/testimonials/'), 'Lovely')

    def test_add_offer_and_price(self):
        self.client.force_login(self.owner)
        self.client.post('/dashboard/offers/add/', {'title': 'Easter cake', 'is_active': 'on'})
        self.assertContains(self.client.get('/'), 'Easter cake')
        self.client.post('/dashboard/prices/add/', {'name': 'Two tier', 'category': 'wedding', 'price': '1850', 'description': 'x', 'image': photo_file()})
        self.assertContains(self.client.get('/dashboard/prices/'), 'R1850')
        self.assertNotContains(self.client.get('/menu/'), '1850')
