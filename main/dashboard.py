"""Private staff dashboard: orders, photos, reviews, offers and the price list."""
import re
from datetime import timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import GalleryImage, MenuItem, Order, SeasonalOffer, Testimonial

# "image/*" would let iPhones send HEIC files; naming the types makes them send JPEG
PHOTO_TYPES = 'image/jpeg,image/png,image/webp'
MAX_PHOTOS = 20
MAX_PHOTO_MB = 15


class PhotoInput(forms.ClearableFileInput):
    def __init__(self, attrs=None):
        super().__init__({'accept': PHOTO_TYPES, **(attrs or {})})


class MultiplePhotoInput(PhotoInput):
    allow_multiple_selected = True


class MultiplePhotoField(forms.ImageField):
    widget = MultiplePhotoInput

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data]
        files = [f for f in files if f]
        if not files:
            raise forms.ValidationError('Please choose at least one photo.')
        if len(files) > MAX_PHOTOS:
            raise forms.ValidationError(f'Please upload up to {MAX_PHOTOS} photos at a time.')
        photos = []
        for f in files:
            if f.size > MAX_PHOTO_MB * 1024 * 1024:
                raise forms.ValidationError(f'{f.name} is larger than {MAX_PHOTO_MB} MB.')
            try:
                photos.append(super().clean(f, initial))
            except forms.ValidationError:
                raise forms.ValidationError(f'{f.name} is not a photo we can use. Please use JPG, PNG or WebP.')
        return photos


class UploadForm(forms.Form):
    photos = MultiplePhotoField(label='Photos', help_text=f'You can choose up to {MAX_PHOTOS} at once.')
    category = forms.ChoiceField(choices=GalleryImage.CATEGORY_CHOICES)
    title = forms.CharField(label='Name', max_length=100, required=False,
                            help_text='Customers see this name. Leave it blank to use the category name.')


class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ['name', 'phone', 'email', 'item', 'date', 'notes', 'reference_image', 'notified']
        labels = {'name': 'Customer name', 'item': 'What they want', 'date': 'Date needed', 'notified': 'Done'}
        widgets = {
            'date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 4}),
            'reference_image': PhotoInput,
        }


class PhotoForm(forms.ModelForm):
    class Meta:
        model = GalleryImage
        fields = ['title', 'category', 'image']
        labels = {'title': 'Name', 'image': 'Photo'}
        widgets = {'image': PhotoInput}


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Testimonial
        fields = ['name', 'location', 'message', 'is_approved']
        labels = {'is_approved': 'Show on website'}


class OfferForm(forms.ModelForm):
    class Meta:
        model = SeasonalOffer
        fields = ['title', 'text', 'image', 'is_active']
        labels = {'text': 'Short description', 'image': 'Photo'}
        help_texts = {'title': "For example: Valentine's heart cake"}
        widgets = {'text': forms.Textarea(attrs={'rows': 3}), 'image': PhotoInput}


class PriceForm(forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = ['name', 'category', 'price', 'description', 'image']
        labels = {'price': 'Price (R)', 'image': 'Photo'}
        widgets = {'image': PhotoInput, 'description': forms.Textarea(attrs={'rows': 3})}


# "toggle" is the yes/no field that the one-tap buttons switch
SECTIONS = {
    'orders': {'label': 'Orders', 'one': 'order', 'icon': 'fa-receipt', 'model': Order, 'form': OrderForm, 'toggle': 'notified'},
    'photos': {'label': 'Photos', 'one': 'photo', 'icon': 'fa-images', 'model': GalleryImage, 'form': PhotoForm},
    'reviews': {'label': 'Reviews', 'one': 'review', 'icon': 'fa-star', 'model': Testimonial, 'form': ReviewForm, 'toggle': 'is_approved'},
    'offers': {'label': 'Offers', 'one': 'offer', 'icon': 'fa-tag', 'model': SeasonalOffer, 'form': OfferForm, 'toggle': 'is_active'},
    'prices': {'label': 'Prices', 'one': 'price', 'icon': 'fa-coins', 'model': MenuItem, 'form': PriceForm},
}


def allowed(user, section, action='view'):
    return user.has_perm(f"main.{action}_{SECTIONS[section]['model']._meta.model_name}")


def staff_only(section=None, action='view'):
    """Staff login required, and the same per-section permissions as Django admin."""
    def decorator(view):
        @never_cache
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request.user.is_staff:
                raise PermissionDenied
            name = section or kwargs.get('section')
            if name:
                if name not in SECTIONS:
                    raise Http404
                if not allowed(request.user, name, action):
                    raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


def page(request, template, section, **context):
    context.update({
        'section': section,
        'info': SECTIONS.get(section),
        'nav': [dict(key=k, label=s['label'], icon=s['icon']) for k, s in SECTIONS.items() if allowed(request.user, k)],
        'new_order_count': Order.objects.filter(notified=False).count() if allowed(request.user, 'orders') else 0,
        'pending_review_count': Testimonial.objects.filter(is_approved=False).count() if allowed(request.user, 'reviews') else 0,
        'can': {a: allowed(request.user, section, a) for a in ('add', 'change', 'delete')} if section in SECTIONS else {},
    })
    return render(request, f'dashboard/{template}.html', context)


def paginate(request, queryset, size=24):
    return Paginator(queryset, size).get_page(request.GET.get('page'))


def upcoming_first(queryset):
    """Soonest orders on top; orders whose date has passed go to the end"""
    passed = Case(When(date__lt=timezone.localdate(), then=Value(1)), default=Value(0), output_field=IntegerField())
    return queryset.annotate(passed=passed).order_by('passed', 'date')


def whatsapp_number(phone):
    digits = re.sub(r'\D', '', phone)
    return '27' + digits[1:] if len(digits) == 10 and digits.startswith('0') else digits


@staff_only()
def overview(request):
    today = timezone.localdate()
    context = {}
    if allowed(request.user, 'orders'):
        new = Order.objects.filter(notified=False)
        context['orders'] = upcoming_first(new)[:6]
        context['due_count'] = new.filter(date__range=(today, today + timedelta(days=7))).count()
    if allowed(request.user, 'reviews'):
        context['reviews'] = Testimonial.objects.filter(is_approved=False)[:3]
    if allowed(request.user, 'photos'):
        context['photo_count'] = GalleryImage.objects.count()
        context['can_upload'] = allowed(request.user, 'photos', 'add')
    return page(request, 'overview', 'overview', today=today, **context)


@staff_only('orders')
def orders(request):
    show = request.GET.get('show', 'new')
    query = request.GET.get('q', '').strip()
    rows = Order.objects.all()
    if query:
        # A search looks through every order, whichever tab is open
        show = 'all'
        rows = rows.filter(Q(name__icontains=query) | Q(phone__icontains=query) | Q(item__icontains=query) | Q(email__icontains=query))
    elif show == 'done':
        rows = rows.filter(notified=True)
    elif show != 'all':
        show = 'new'
        rows = upcoming_first(rows.filter(notified=False))
    return page(request, 'orders', 'orders', rows=paginate(request, rows), show=show, query=query, today=timezone.localdate())


@staff_only('orders')
def order_detail(request, pk):
    order = get_object_or_404(Order, pk=pk)
    return page(request, 'order_detail', 'orders', order=order, whatsapp=whatsapp_number(order.phone), today=timezone.localdate())


@staff_only('photos')
def photos(request):
    counts = {r['category']: r['n'] for r in GalleryImage.objects.order_by().values('category').annotate(n=Count('id'))}
    categories = [{'key': k, 'label': label, 'count': counts.get(k, 0)} for k, label in GalleryImage.CATEGORY_CHOICES]
    current = request.GET.get('category', '')
    rows = GalleryImage.objects.all()
    if current in dict(GalleryImage.CATEGORY_CHOICES):
        rows = rows.filter(category=current)
    else:
        current = ''
    return page(request, 'photos', 'photos', rows=paginate(request, rows), categories=categories, current=current, total=sum(counts.values()))


@staff_only('photos', 'add')
def upload(request):
    form = UploadForm(request.POST or None, request.FILES or None, initial={'category': request.GET.get('category')})
    if request.method == 'POST' and form.is_valid():
        category = form.cleaned_data['category']
        title = form.cleaned_data['title'] or dict(GalleryImage.CATEGORY_CHOICES)[category]
        files = form.cleaned_data['photos']
        for f in files:
            GalleryImage.objects.create(title=title, category=category, image=f)
        messages.success(request, f"{len(files)} photo{'' if len(files) == 1 else 's'} added to the website.")
        return redirect(f"{request.path.replace('upload/', '')}?category={category}")
    return page(request, 'form', 'photos', form=form, heading='Upload photos', submit='Upload')


@staff_only('reviews')
def reviews(request):
    rows = Testimonial.objects.order_by('is_approved', '-created_at')
    return page(request, 'reviews', 'reviews', rows=paginate(request, rows))


@staff_only('offers')
def offers(request):
    rows = SeasonalOffer.objects.all()
    return page(request, 'offers', 'offers', rows=paginate(request, rows), live=rows.filter(is_active=True).first())


@staff_only('prices')
def prices(request):
    return page(request, 'prices', 'prices', rows=paginate(request, MenuItem.objects.order_by('category', 'name')))


def save_form(request, section, instance=None):
    info = SECTIONS[section]
    form = info['form'](request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        messages.success(request, f"{info['one'].capitalize()} saved.")
        return redirect('dashboard_order', pk=saved.pk) if section == 'orders' else redirect(f'dashboard_{section}')
    heading = f"{'Edit' if instance else 'Add'} {info['one']}"
    return page(request, 'form', section, form=form, heading=heading, submit='Save', object=instance)


@staff_only(action='add')
def add(request, section):
    return redirect('dashboard_upload') if section == 'photos' else save_form(request, section)


@staff_only(action='change')
def edit(request, section, pk):
    return save_form(request, section, get_object_or_404(SECTIONS[section]['model'], pk=pk))


@staff_only(action='delete')
def delete(request, section, pk):
    item = get_object_or_404(SECTIONS[section]['model'], pk=pk)
    if request.method == 'POST':
        item.delete()
        messages.success(request, f"{SECTIONS[section]['one'].capitalize()} deleted.")
        return redirect(f'dashboard_{section}')
    return page(request, 'delete', section, object=item)


@require_POST
@staff_only(action='change')
def toggle(request, section, pk):
    field = SECTIONS[section].get('toggle')
    if not field:
        raise Http404
    item = get_object_or_404(SECTIONS[section]['model'], pk=pk)
    # The button says which state it wants, so a double tap can't undo itself
    setattr(item, field, request.POST.get('on') == '1')
    item.save(update_fields=[field])
    back = request.POST.get('next', '')
    if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(back)
    return redirect(f'dashboard_{section}')
