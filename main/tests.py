import io
import json
import tempfile
import time
from datetime import date

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .images import convert_existing
from .models import FAQ, Category, GalleryImage, MenuItem, Order, SeasonalOffer, SiteContent, Testimonial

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
                 'categories/', 'faqs/', 'website/', 'staff/', 'staff/new/', f'staff/{self.owner.pk}/', 'password/', 'more/',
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
        for p in ('photos/upload/', 'orders/', f'orders/{self.order.pk}/edit/', 'reviews/', 'website/', 'staff/', 'categories/'):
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

    def test_categories_can_be_added_renamed_moved_hidden_and_deleted(self):
        self.client.force_login(self.owner)
        self.client.post('/dashboard/categories/add/', {'name': 'Graduation Cakes', 'is_visible': 'on'})
        category = Category.objects.get(key='graduation-cakes')
        self.client.post('/dashboard/photos/upload/', {'category': category.key, 'photos': [photo_file()]})
        self.client.post(f'/dashboard/categories/{category.pk}/edit/', {'name': 'Graduation', 'is_visible': 'on'})
        self.assertContains(self.client.get('/menu/graduation-cakes/'), '<h1>Graduation</h1>', html=True)
        for _ in range(12):
            self.client.post(f'/dashboard/categories/{category.pk}/move/', {'to': 'up'})
        self.assertEqual(Category.objects.first(), category)
        self.client.post(f'/dashboard/categories/{category.pk}/delete/')
        self.assertTrue(Category.objects.filter(pk=category.pk).exists(), 'a category with photos must not be deleted')
        self.client.post(f'/dashboard/categories/{category.pk}/toggle/', {'on': 0})
        self.client.get('/dashboard/categories/')  # shows and clears the notices
        self.assertNotContains(self.client.get('/menu/'), 'Graduation')
        self.assertEqual(self.client.get('/menu/graduation-cakes/').status_code, 404)
        self.assertNotContains(self.client.get('/gallery/'), 'data-lightbox="/media')
        GalleryImage.objects.all().delete()
        self.client.post(f'/dashboard/categories/{category.pk}/delete/')
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())

    def test_faqs_are_escaped_and_editable(self):
        self.client.force_login(self.owner)
        self.client.post('/dashboard/faqs/add/', {'question': 'Eggless?', 'answer': '<script>x</script> Yes'})
        response = self.client.get('/faq/')
        self.assertContains(response, 'Eggless?')
        self.assertNotContains(response, '<script>x')
        self.assertEqual(FAQ.objects.last().question, 'Eggless?')

    def website_data(self, **changes):
        site = SiteContent.load()
        data = {f.name: getattr(site, f.name) for f in SiteContent._meta.fields if f.name not in ('id', 'cover_photo', 'about_photo')}
        return {**data, **changes}

    def test_website_wording_photo_and_contacts(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get('/'), 'Baked for <em>moments</em> that matter')
        response = self.client.post('/dashboard/website/', self.website_data(
            headline='Sweet days start here', highlight='Sweet', phone='073 111 2222', email='new@example.com', tiktok='', cover_photo=photo_file()))
        self.assertRedirects(response, '/dashboard/website/')
        self.client.logout()
        page = self.client.get('/')
        for text in ('<em>Sweet</em> days start here', 'https://wa.me/27731112222', 'new@example.com', 'yb-cover--photo', '/media/site/cake.webp'):
            self.assertContains(page, text)
        self.assertNotContains(page, 'tiktok')

    def test_website_refuses_mistakes(self):
        self.client.force_login(self.owner)
        for changes in ({'highlight': 'banana'}, {'phone': '12'}, {'facebook': 'javascript:alert(1)'}):
            self.assertContains(self.client.post('/dashboard/website/', self.website_data(**changes)), 'Nothing was saved yet')

    def test_order_emails_go_to_the_address_on_the_dashboard(self):
        SiteContent.objects.update_or_create(pk=1, defaults={'email': 'shop@example.com'})
        self.client.post('/order/', {'name': 'A', 'phone': '1', 'item': 'x', 'date': '2030-01-01', 'email': 'c@example.com', 'form_rendered_at': str(time.time() - 60)})
        self.assertEqual([m.to for m in mail.outbox], [['shop@example.com'], ['c@example.com']])
        self.assertIn('wa.me/27849523821', mail.outbox[1].body)

    def test_owner_can_add_a_helper_and_change_their_access(self):
        self.client.force_login(self.owner)
        data = {'first_name': 'Zintle', 'username': 'zintle', 'password': 'sugar-Rush-88', 'role': 'helper', 'sections': ['photos'], 'is_active': 'on'}
        self.assertRedirects(self.client.post('/dashboard/staff/new/', data), '/dashboard/staff/')
        helper = User.objects.get(username='zintle')
        self.assertTrue(self.client.login(username='zintle', password='sugar-Rush-88'))
        self.assertEqual(self.client.get('/dashboard/photos/upload/').status_code, 200)
        for p in ('orders/', 'staff/', 'website/'):
            self.assertEqual(self.client.get('/dashboard/' + p).status_code, 403, p)
        self.assertEqual(self.client.post(f'/dashboard/staff/{helper.pk}/', {**data, 'role': 'owner'}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(f'/dashboard/staff/{helper.pk}/', {**data, 'password': '', 'sections': ['orders']})
        self.assertTrue(self.client.login(username='zintle', password='sugar-Rush-88'), 'an empty box must keep the password')
        self.assertEqual(self.client.get('/dashboard/orders/').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/photos/').status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(f'/dashboard/staff/{helper.pk}/', {**data, 'password': '', 'sections': ['orders'], 'is_active': ''})
        self.assertFalse(self.client.login(username='zintle', password='sugar-Rush-88'))
        self.client.force_login(self.owner)
        form = self.client.get(f'/dashboard/staff/{helper.pk}/').context['form']
        self.assertEqual(form.initial['sections'], ['orders'], 'blocking someone must not lose their ticks')

    def test_owner_cannot_lock_themselves_out(self):
        self.client.force_login(self.owner)
        response = self.client.post(f'/dashboard/staff/{self.owner.pk}/', {'username': 'owner', 'role': 'helper', 'sections': ['photos'], 'is_active': 'on'})
        self.assertContains(response, 'remove your own access')
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_superuser)
        self.assertTrue(self.owner.check_password('pw'))

    def test_change_own_password_keeps_you_logged_in(self):
        self.client.force_login(self.owner)
        self.client.post('/dashboard/password/', {'old_password': 'pw', 'new_password1': 'sugar-Rush-88', 'new_password2': 'sugar-Rush-88'})
        self.assertEqual(self.client.get('/dashboard/').status_code, 200)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password('sugar-Rush-88'))

    def test_django_admin_still_works(self):
        self.client.force_login(self.owner)
        GalleryImage.objects.create(title='x', category='kids', image=photo_file())
        for p in ('galleryimage/', 'galleryimage/add/', 'menuitem/add/', 'category/', 'sitecontent/'):
            self.assertEqual(self.client.get('/admin/main/' + p).status_code, 200, p)
