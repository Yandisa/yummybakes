"""Private staff dashboard: everything the owner needs to run the shop and edit the website."""
from datetime import timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import password_validation, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Permission, User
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

from .models import (
    FAQ, Category, GalleryImage, MenuItem, Order, SeasonalOffer, SiteContent, Testimonial, category_choices, phone_digits,
)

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
    category = forms.ChoiceField(choices=category_choices)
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
    category = forms.ChoiceField(choices=category_choices)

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
    category = forms.ChoiceField(choices=category_choices)

    class Meta:
        model = MenuItem
        fields = ['name', 'category', 'price', 'description', 'image']
        labels = {'price': 'Price (R)', 'image': 'Photo'}
        widgets = {'image': PhotoInput, 'description': forms.Textarea(attrs={'rows': 3})}


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'cover', 'is_visible']
        labels = {'cover': 'Cover photo'}
        help_texts = {'cover': 'Leave empty to use the newest photo.',
                      'is_visible': 'A category appears once it has at least one photo.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['cover'].queryset = GalleryImage.objects.filter(category=self.instance.key)
            self.fields['cover'].empty_label = 'Newest photo'
        else:
            del self.fields['cover']


class FAQForm(forms.ModelForm):
    class Meta:
        model = FAQ
        fields = ['question', 'answer']
        widgets = {'answer': forms.Textarea(attrs={'rows': 5})}


class SiteForm(forms.ModelForm):
    GROUPS = [
        ('Homepage cover', ['tagline', 'headline', 'highlight', 'intro', 'fact', 'place', 'cover_photo']),
        ('About page', ['about_heading', 'about_text', 'about_quote', 'about_photo', 'delivery']),
        ('Contact details', ['phone', 'email', 'instagram', 'facebook', 'tiktok']),
        ('Orders and footer', ['order_note', 'footer_text']),
    ]

    class Meta:
        model = SiteContent
        exclude = []
        widgets = {'cover_photo': PhotoInput, 'about_photo': PhotoInput, 'intro': forms.Textarea(attrs={'rows': 3}),
                   'about_text': forms.Textarea(attrs={'rows': 8}), 'delivery': forms.Textarea(attrs={'rows': 3}),
                   'order_note': forms.Textarea(attrs={'rows': 3})}
        help_texts = {
            'highlight': 'Must match a word in the headline exactly.',
            'cover_photo': 'Leave empty to keep the current cake. A wide photo with the cake on the right works best.',
            'about_photo': 'Leave empty to keep the current photo.',
            'about_text': 'Leave an empty line to start a new paragraph.',
            'email': 'New orders and messages are sent here.',
        }

    def clean_phone(self):
        phone = self.cleaned_data['phone']
        if len(phone_digits(phone)) < 9:
            raise forms.ValidationError('Please enter the full phone number.')
        return phone

    def clean(self):
        data = super().clean()
        if data.get('highlight') and data['highlight'] not in data.get('headline', ''):
            self.add_error('highlight', 'This word is not in the headline.')
        return data

    def groups(self):
        return [(title, [self[name] for name in names]) for title, names in self.GROUPS]


class StaffForm(forms.ModelForm):
    OWNER, HELPER = 'owner', 'helper'
    role = forms.ChoiceField(choices=[(HELPER, 'Helper: only the sections ticked below'), (OWNER, 'Owner: everything, including staff logins')])
    sections = forms.MultipleChoiceField(label='What a helper can manage', required=False, widget=forms.CheckboxSelectMultiple)
    password = forms.CharField(widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}), strip=False)

    class Meta:
        model = User
        fields = ['first_name', 'username', 'password', 'role', 'sections', 'is_active']
        labels = {'first_name': 'Name', 'is_active': 'Can log in'}
        help_texts = {'username': 'They log in with this. Letters and numbers, no spaces.', 'is_active': ''}

    def __init__(self, *args, editor, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.fields['sections'].choices = [(k, label) for k, (label, _) in HELPER_SECTIONS.items()]
        if self.instance.pk:
            self.fields['password'].required = False
            self.fields['password'].label = 'New password'
            self.fields['password'].help_text = 'Leave empty to keep the current one.'
            self.initial.pop('password', None)
            self.initial['role'] = self.OWNER if self.instance.is_superuser else self.HELPER
            # Read the ticks directly: has_perm() says no to everything for someone who can't log in
            held = set(self.instance.user_permissions.filter(content_type__app_label='main').values_list('codename', flat=True))
            self.initial['sections'] = [k for k, (_, model) in HELPER_SECTIONS.items() if f'change_{model._meta.model_name}' in held]

    def clean(self):
        data = super().clean()
        if data.get('password'):
            try:
                password_validation.validate_password(data['password'], self.instance)
            except forms.ValidationError as error:
                self.add_error('password', error)
        if self.instance == self.editor and (data.get('role') != self.OWNER or not data.get('is_active')):
            raise forms.ValidationError("You can't remove your own access. Ask another owner to do it.")
        if data.get('role') == self.HELPER and not data.get('sections'):
            self.add_error('sections', 'Tick at least one section.')
        return data

    def save(self, commit=True):
        # An empty password box means "no change", so put the stored one back
        password = self.cleaned_data['password']
        if password:
            self.instance.set_password(password)
        else:
            self.instance.password = User.objects.values_list('password', flat=True).get(pk=self.instance.pk)
        self.instance.is_staff = True
        self.instance.is_superuser = self.cleaned_data['role'] == self.OWNER
        user = super().save()
        models = [HELPER_SECTIONS[k][1]._meta.model_name for k in self.cleaned_data['sections']]
        user.user_permissions.remove(*user.user_permissions.filter(content_type__app_label='main'))
        user.user_permissions.add(*Permission.objects.filter(content_type__app_label='main', content_type__model__in=models))
        return user


# "toggle" is the yes/no field that the one-tap buttons switch
SECTIONS = {
    'orders': {'label': 'Orders', 'one': 'order', 'icon': 'fa-receipt', 'model': Order, 'form': OrderForm, 'toggle': 'notified'},
    'photos': {'label': 'Photos', 'one': 'photo', 'icon': 'fa-images', 'model': GalleryImage, 'form': PhotoForm},
    'categories': {'label': 'Categories', 'one': 'category', 'icon': 'fa-layer-group', 'model': Category, 'form': CategoryForm, 'toggle': 'is_visible', 'sortable': True},
    'reviews': {'label': 'Reviews', 'one': 'review', 'icon': 'fa-star', 'model': Testimonial, 'form': ReviewForm, 'toggle': 'is_approved'},
    'offers': {'label': 'Offers', 'one': 'offer', 'icon': 'fa-tag', 'model': SeasonalOffer, 'form': OfferForm, 'toggle': 'is_active'},
    'faqs': {'label': 'FAQs', 'one': 'question', 'icon': 'fa-circle-question', 'model': FAQ, 'form': FAQForm, 'sortable': True},
    'prices': {'label': 'Prices', 'one': 'price', 'icon': 'fa-coins', 'model': MenuItem, 'form': PriceForm},
}


# What an owner can tick for a helper
HELPER_SECTIONS = {**{k: (s['label'], s['model']) for k, s in SECTIONS.items()}, 'website': ('Website wording and photos', SiteContent)}


def permission(model, action):
    return f'main.{action}_{model._meta.model_name}'


def allowed(user, section, action='view'):
    return user.has_perm(permission(SECTIONS[section]['model'], action))


def can_edit_website(user):
    return user.has_perm(permission(SiteContent, 'change'))


def is_owner(user):
    return user.is_superuser


def staff_only(section=None, action='view', test=None):
    """Staff login required, and the same per-section permissions as Django admin."""
    def decorator(view):
        @never_cache
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request.user.is_staff:
                raise PermissionDenied
            if test and not test(request.user):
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


def menu_items(user):
    items = [{'key': k, 'label': s['label'], 'icon': s['icon']} for k, s in SECTIONS.items() if allowed(user, k)]
    if can_edit_website(user):
        items.append({'key': 'website', 'label': 'Website', 'icon': 'fa-pen-to-square'})
    if is_owner(user):
        items.append({'key': 'staff', 'label': 'Staff', 'icon': 'fa-users'})
    # Phones have room for the first three; the rest sit behind "More"
    for i, item in enumerate(items):
        item['extra'] = i >= 3
    return items


def page(request, template, section, **context):
    context.setdefault('back_label', '')
    context.update({
        'section': section,
        'info': SECTIONS.get(section),
        'nav': menu_items(request.user),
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


def with_category_names(rows):
    names = dict(category_choices())
    for row in rows:
        row.category_name = names.get(row.category, row.category)
    return rows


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
    return page(request, 'order_detail', 'orders', order=order, whatsapp=phone_digits(order.phone), today=timezone.localdate())


@staff_only('photos')
def photos(request):
    counts = {r['category']: r['n'] for r in GalleryImage.objects.order_by().values('category').annotate(n=Count('id'))}
    categories = [{'key': k, 'label': label, 'count': counts.get(k, 0)} for k, label in category_choices()]
    current = request.GET.get('category', '')
    rows = GalleryImage.objects.all()
    if current in dict(category_choices()):
        rows = rows.filter(category=current)
    else:
        current = ''
    return page(request, 'photos', 'photos', rows=with_category_names(paginate(request, rows)), categories=categories, current=current, total=sum(counts.values()))


@staff_only('photos', 'add')
def upload(request):
    form = UploadForm(request.POST or None, request.FILES or None, initial={'category': request.GET.get('category')})
    if request.method == 'POST' and form.is_valid():
        category = form.cleaned_data['category']
        title = form.cleaned_data['title'] or dict(category_choices())[category]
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
    return page(request, 'prices', 'prices', rows=with_category_names(paginate(request, MenuItem.objects.order_by('category', 'name'))))


@staff_only('categories')
def categories(request):
    counts = {r['category']: r['n'] for r in GalleryImage.objects.order_by().values('category').annotate(n=Count('id'))}
    rows = list(Category.objects.all())
    for row in rows:
        row.photos = counts.get(row.key, 0)
    return page(request, 'categories', 'categories', rows=rows)


@staff_only('faqs')
def faqs(request):
    return page(request, 'faqs', 'faqs', rows=FAQ.objects.all())


@staff_only(test=can_edit_website)
def website(request):
    form = SiteForm(request.POST or None, request.FILES or None, instance=SiteContent.load())
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Website updated.')
        return redirect('dashboard_website')
    return page(request, 'website', 'website', form=form)


@staff_only(test=is_owner)
def staff(request):
    return page(request, 'staff', 'staff', rows=User.objects.filter(is_staff=True).order_by('-is_superuser', 'username'))


@staff_only(test=is_owner)
def staff_form(request, pk=None):
    person = get_object_or_404(User, pk=pk, is_staff=True) if pk else None
    form = StaffForm(request.POST or None, instance=person, editor=request.user)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        if user == request.user:
            update_session_auth_hash(request, user)
        messages.success(request, f'Login for {user.first_name or user.username} saved.')
        return redirect('dashboard_staff')
    return page(request, 'form', 'staff', form=form, heading='Edit login' if pk else 'Add a staff login', submit='Save', back_label='Staff')


@staff_only()
def password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, 'Your password was changed.')
        return redirect('dashboard')
    return page(request, 'form', 'more', form=form, heading='Change my password', submit='Change password', back_label='More')


@staff_only()
def more(request):
    return page(request, 'more', 'more')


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
    if section == 'categories' and item.in_use():
        messages.error(request, f'"{item}" still has photos or prices. Move or delete those first, or hide the category instead.')
        return redirect('dashboard_categories')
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


@require_POST
@staff_only(action='change')
def move(request, section, pk):
    """Move a category or question one place up or down"""
    if not SECTIONS[section].get('sortable'):
        raise Http404
    model = SECTIONS[section]['model']
    rows = list(model.objects.all())
    here = next((i for i, row in enumerate(rows) if row.pk == pk), None)
    if here is None:
        raise Http404
    there = here - 1 if request.POST.get('to') == 'up' else here + 1
    if 0 <= there < len(rows):
        rows[here], rows[there] = rows[there], rows[here]
        for i, row in enumerate(rows):
            row.order = i
        model.objects.bulk_update(rows, ['order'])
    return redirect(f'dashboard_{section}')
