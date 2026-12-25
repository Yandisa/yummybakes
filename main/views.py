import os
import io
import logging
import mimetypes
import urllib.request
from urllib.parse import quote
from collections import defaultdict

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_http_methods
from django.core.mail import EmailMessage, EmailMultiAlternatives, send_mail
from django.template.loader import render_to_string

from .models import Category, FAQ, GalleryImage, Order, SeasonalOffer, SiteContent, Testimonial
from .forms import TestimonialForm, OrderForm, ContactForm
from .spam_protection import is_rate_limited

logger = logging.getLogger(__name__)

# The server may not know this type, and browsers can refuse images sent without it
mimetypes.add_type('image/webp', '.webp')


def get_category_cards():
    """One card per visible category that has photos, in the order chosen on the dashboard"""
    photos = defaultdict(list)
    for img in GalleryImage.objects.order_by('-uploaded_at'):
        photos[img.category].append(img)
    cards = []
    for category in Category.objects.filter(is_visible=True).select_related('cover'):
        images = photos.get(category.key)
        if images:
            cover = category.cover if category.cover in images else images[0]
            cards.append({'key': category.key, 'label': category.name, 'image_url': cover.image.url, 'item_count': len(images)})
    return cards


def home(request):
    return render(request, 'main/home.html', {
        'category_cards': get_category_cards()[:4],
        'offer': SeasonalOffer.objects.filter(is_active=True).first(),
        'testimonials': Testimonial.objects.filter(is_approved=True).order_by('-created_at')[:3],
    })


def manifest(request):
    return render(request, 'pwa/manifest.webmanifest', content_type='application/manifest+json')


def service_worker(request):
    """Served from the site root so it can cover every page"""
    response = render(request, 'pwa/sw.js', content_type='application/javascript')
    response['Cache-Control'] = 'no-cache'
    return response


def offline(request):
    return render(request, 'pwa/offline.html')


def about(request):
    return render(request, 'main/about.html')


def menu(request):
    """Show all categories that have at least one GalleryImage — one face card per category"""
    return render(request, 'main/menu.html', {'category_cards': get_category_cards()})


def menu_category(request, category):
    """Show all gallery images in a specific category"""
    category = get_object_or_404(Category, key=category, is_visible=True)
    return render(request, 'main/menu_category.html', {
        'gallery_images': GalleryImage.objects.filter(category=category.key).order_by('-uploaded_at'),
        'category_label': category.name,
    })


def gallery(request):
    hidden = Category.objects.filter(is_visible=False).values('key')
    images = GalleryImage.objects.exclude(category__in=hidden).order_by('-uploaded_at')
    return render(request, 'main/gallery.html', {'images': images})


def faq(request):
    return render(request, 'main/faq.html', {'faqs': FAQ.objects.all()})


@require_http_methods(["GET", "POST"])
def order(request):
    initial_data = {}
    selected_image_url = None

    if request.method == 'GET':
        if 'item' in request.GET:
            initial_data['item'] = request.GET['item']
        if 'img_url' in request.GET:
            selected_image_url = request.GET['img_url']

    if request.method == 'POST':
        selected_image_url = request.POST.get('selected_image_url')

    form = OrderForm(request.POST or None, request.FILES or None, initial=initial_data)

    if request.method == 'POST':
        if is_rate_limited(request, 'order', limit=5, window_seconds=3600):
            messages.error(request, "You've submitted too many orders recently. Please try again later, or contact us via WhatsApp.")
            return render(request, 'main/order.html', {
                'form': form,
                'selected_image_url': selected_image_url,
            })

        if form.is_valid():
            order_obj = form.save(commit=False)

            # Auto-attach gallery image if no reference image uploaded
            if not order_obj.reference_image and selected_image_url:
                try:
                    # Build absolute path from media URL
                    media_url = settings.MEDIA_URL
                    if selected_image_url.startswith(media_url):
                        relative_path = selected_image_url[len(media_url):]
                        full_path = os.path.join(settings.MEDIA_ROOT, relative_path)
                        if os.path.exists(full_path):
                            with open(full_path, 'rb') as f:
                                filename = os.path.basename(full_path)
                                order_obj.reference_image.save(filename, ContentFile(f.read()), save=False)
                except Exception as e:
                    logger.warning(f"[ORDER] Could not attach gallery image: {e}")

            order_obj.save()
            logger.info(f"[ORDER] New order placed by {order_obj.name}")

            image_url = request.build_absolute_uri(order_obj.reference_image.url) if order_obj.reference_image else None

            # Send HTML admin email
            try:
                subject = f"New Order from {order_obj.name}"
                html_body = render_to_string('emails/admin_order_notification.html', {
                    'order': order_obj,
                    'image_url': image_url
                })

                admin_email = EmailMultiAlternatives(
                    subject=subject,
                    body="New order received (see HTML version)",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[SiteContent.load().email],
                )
                admin_email.attach_alternative(html_body, "text/html")

                if order_obj.reference_image:
                    admin_email.attach_file(order_obj.reference_image.path)

                admin_email.send(fail_silently=False)
            except Exception as e:
                logger.warning(f"[EMAIL_ERROR] Failed to send admin email: {e}")
                messages.warning(request, "⚠️ Order saved, but admin email failed.")

            # Send customer confirmation
            if order_obj.email:
                try:
                    html_content = render_to_string('emails/order_confirmation.html', {'order': order_obj, 'site': SiteContent.load()})
                    customer_email = EmailMessage(
                        subject="Your Yummy Bakes Order Confirmation",
                        body=html_content,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to=[order_obj.email],
                    )
                    customer_email.content_subtype = "html"
                    customer_email.send(fail_silently=False)
                except Exception as e:
                    logger.warning(f"[EMAIL_ERROR] Failed to send customer confirmation: {e}")
                    messages.warning(request, "⚠️ Confirmation email to customer failed.")

            return redirect('thank_you', order_id=order_obj.id)
        else:
            messages.error(request, "⚠️ Please correct the errors below.")

    return render(request, 'main/order.html', {
        'form': form,
        'selected_image_url': selected_image_url,
    })


def thank_you(request, order_id):
    order = get_object_or_404(Order, id=order_id)

    message = (
        "Order Confirmation:\n"
        f"Name: {order.name}\n"
        f"Phone: {order.phone}\n"
        f"Item: {order.item}\n"
        f"Date: {order.date.strftime('%Y-%m-%d')}\n"
        f"Notes: {order.notes or 'None'}"
    )

    whatsapp_url = f"https://wa.me/{SiteContent.load().phone_digits}?text={quote(message)}"

    return render(request, 'main/thank_you.html', {
        'order': order,
        'whatsapp_url': whatsapp_url
    })


def testimonials(request):
    approved_testimonials = Testimonial.objects.filter(is_approved=True).order_by('-created_at')[:10]
    form = TestimonialForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            testimonial = form.save(commit=False)
            testimonial.ip_address = request.META.get('REMOTE_ADDR', 'unknown')
            testimonial.save()
            logger.info(f"[TESTIMONIAL] New submission from {testimonial.name}")
            messages.success(request, "Thank you! Your testimonial is pending approval.")
            return redirect('testimonials')
        else:
            messages.error(request, "Please correct the errors below.")
    return render(request, 'main/testimonials.html', {'testimonials': approved_testimonials, 'form': form})


def serve_protected_media(request, path):
    safe_path = os.path.normpath(path).lstrip('/')
    full_path = os.path.abspath(os.path.join(settings.MEDIA_ROOT, safe_path))
    if not full_path.startswith(os.path.abspath(settings.MEDIA_ROOT)):
        logger.warning(f"[SECURITY] Directory traversal blocked: {safe_path}")
        raise PermissionDenied("Invalid media path.")
    if not os.path.exists(full_path):
        logger.info(f"[404] Media not found: {safe_path}")
        raise Http404("File not found.")
    mime_type, _ = mimetypes.guess_type(full_path)
    mime_type = mime_type or 'application/octet-stream'
    response = FileResponse(open(full_path, 'rb'), content_type=mime_type)
    max_age = getattr(settings, 'MEDIA_CACHE_MAX_AGE', 60 * 60 * 24 * 30)
    response['Cache-Control'] = f'public, max-age={max_age}'
    return response


def contact(request):
    form = ContactForm(request.POST or None)

    if request.method == 'POST':
        if is_rate_limited(request, 'contact', limit=5, window_seconds=3600):
            messages.error(request, "You've submitted too many messages recently. Please try again later.")
            return redirect('contact')

        if form.is_valid():
            name = form.cleaned_data['name']
            email = form.cleaned_data['email']
            message = form.cleaned_data['message']

            full_message = f"Message from {name} ({email}):\n\n{message}"

            send_mail(
                subject=f"New Contact Form Message from {name}",
                message=full_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[SiteContent.load().email],
                fail_silently=False,
            )

            messages.success(request, "Thanks for contacting us! We'll get back to you shortly.")
            return redirect('contact')
        else:
            messages.error(request, "Please correct the errors below and try again.")

    return render(request, 'main/contact.html', {'form': form})


def handler404(request, exception):
    return render(request, '404.html', status=404)

def handler500(request):
    return render(request, 'main/500.html', status=500)

def permission_denied(request, exception=None):
    return render(request, '403.html', status=403)
