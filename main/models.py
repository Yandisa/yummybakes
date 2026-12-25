import re

from django.db import models
from django.utils.text import slugify

from .images import to_webp


def phone_digits(phone):
    """Number in the form WhatsApp links need: 073 123 4567 becomes 27731234567"""
    digits = re.sub(r'\D', '', phone)
    return '27' + digits[1:] if len(digits) == 10 and digits.startswith('0') else digits


class Testimonial(models.Model):
    """Model to store customer testimonials"""
    name = models.CharField(max_length=100)
    location = models.CharField(max_length=100, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_approved = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Testimonial"
        verbose_name_plural = "Testimonials"

    def __str__(self):
        return f"{self.name} ({self.location})"


class GalleryImage(models.Model):
    """Image used as inspiration or sample design"""
    title = models.CharField(max_length=100)
    image = models.ImageField(upload_to='gallery/')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_featured = models.BooleanField(default=False)
    category = models.CharField(max_length=50, default='custom')

    class Meta:
        ordering = ['-uploaded_at']
        verbose_name = "Gallery Image"
        verbose_name_plural = "Gallery Images"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if self.image and not self.image._committed:  # new uploads only
            self.image = to_webp(self.image)
        super().save(*args, **kwargs)


class MenuItem(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    price = models.DecimalField(max_digits=6, decimal_places=2)
    image = models.ImageField(upload_to='menu/')
    category = models.CharField(max_length=50, default='custom')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.image and not self.image._committed:  # new uploads only
            self.image = to_webp(self.image)
        super().save(*args, **kwargs)


class Order(models.Model):
    """Customer order submission"""
    name = models.CharField(max_length=100)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=20)
    item = models.CharField(max_length=100)
    date = models.DateField()
    notes = models.TextField(blank=True)
    reference_image = models.ImageField(upload_to='orders/', blank=True, null=True)
    gallery_design = models.ForeignKey(GalleryImage, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    notified = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Order"
        verbose_name_plural = "Orders"

    def __str__(self):
        return f"{self.name} - {self.item} ({self.date})"

    def save(self, *args, **kwargs):
        if self.reference_image and not self.reference_image._committed:  # new uploads only
            self.reference_image = to_webp(self.reference_image)
        super().save(*args, **kwargs)


class SeasonalOffer(models.Model):
    """Homepage special. The newest one switched on is shown; none means no banner."""
    title = models.CharField(max_length=80, help_text="e.g. Valentine's heart cake, R450")
    text = models.CharField(max_length=200, blank=True)
    image = models.ImageField(upload_to='offers/', blank=True)
    is_active = models.BooleanField("Show on homepage", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Seasonal Offer"
        verbose_name_plural = "Seasonal Offers"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        # Compress new uploads only, not every time the offer is switched on or off
        if self.image and not self.image._committed:
            self.image = to_webp(self.image)
        super().save(*args, **kwargs)


class Category(models.Model):
    """Photos and prices store the category's key, so renaming a category never breaks them"""
    key = models.SlugField(max_length=50, unique=True, editable=False)
    name = models.CharField(max_length=60)
    cover = models.ForeignKey(GalleryImage, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    is_visible = models.BooleanField("Show on website", default=True)
    order = models.PositiveSmallIntegerField(default=999, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.key:
            base = slugify(self.name)[:40] or 'category'
            self.key, n = base, 2
            while Category.objects.filter(key=self.key).exists():
                self.key, n = f'{base}-{n}', n + 1
        super().save(*args, **kwargs)

    def in_use(self):
        return GalleryImage.objects.filter(category=self.key).exists() or MenuItem.objects.filter(category=self.key).exists()


def category_choices():
    return [(c.key, c.name) for c in Category.objects.all()]


class FAQ(models.Model):
    question = models.CharField(max_length=200)
    answer = models.TextField()
    order = models.PositiveSmallIntegerField(default=999, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        verbose_name = "FAQ"

    def __str__(self):
        return self.question


class SiteContent(models.Model):
    """The website's own wording, photos and contact details. There is only one row."""
    tagline = models.CharField(max_length=80, default="It’s where the journey begins")
    headline = models.CharField(max_length=80, default="Baked for moments that matter")
    highlight = models.CharField("Headline word in pink", max_length=40, blank=True, default="moments")
    intro = models.TextField("Introduction", max_length=250, default="Custom cakes, cupcakes and party treats, handcrafted with love in Tsomo for birthdays, weddings and every sweet occasion.")
    fact = models.CharField("Short fact", max_length=40, blank=True, default="500+ cakes delivered")
    place = models.CharField("Location", max_length=60, default="Tsomo, Eastern Cape")
    cover_photo = models.ImageField(upload_to='site/', blank=True)

    about_heading = models.CharField("Heading", max_length=100, default="Meet Xola, the baker behind Yummy Bakes")
    about_text = models.TextField("Your story", default=(
        "What began as a humble kitchen passion has grown into a love for creating joyful, unforgettable bakes. Founded by Xola, "
        "a self-taught baker with an eye for detail and a deep love for celebration.\n\n"
        "From elegant wedding cakes to playful birthday treats, we are proud to be part of your sweetest moments, one slice at a time."))
    about_quote = models.CharField("Quote", max_length=120, blank=True, default="Every bake tells a story, and yours starts here.")
    about_photo = models.ImageField("Photo", upload_to='site/', blank=True)

    phone = models.CharField("Phone and WhatsApp", max_length=20, default="+27 84 952 3821")
    email = models.EmailField(default="xolagaju8@gmail.com")
    instagram = models.URLField("Instagram link", blank=True, default="https://www.instagram.com/xola_gaju")
    facebook = models.URLField("Facebook link", blank=True, default="https://www.facebook.com/xolaabena.gaju")
    tiktok = models.URLField("TikTok link", blank=True, default="https://www.tiktok.com/@xola_gaju")

    delivery = models.TextField("Delivery areas", max_length=250, default="Delivery available across Tsomo, Cofimvaba, Ngcobo, Ngqamakhwe and surrounding areas.")
    order_note = models.TextField("How ordering works", max_length=400, default="After submitting, we will confirm availability, pricing and payment details. A 50% deposit is required to secure your booking.")
    footer_text = models.CharField(max_length=150, default="Handcrafted with love in Tsomo, Eastern Cape, South Africa.")

    class Meta:
        verbose_name = "Website content"
        verbose_name_plural = "Website content"

    def __str__(self):
        return "Website content"

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def save(self, *args, **kwargs):
        self.pk = 1
        if self.cover_photo and not self.cover_photo._committed:
            self.cover_photo = to_webp(self.cover_photo, max_size=(2000, 2000))
        if self.about_photo and not self.about_photo._committed:
            self.about_photo = to_webp(self.about_photo)
        super().save(*args, **kwargs)

    @property
    def headline_parts(self):
        """Text before, inside and after the pink word"""
        if self.highlight and self.highlight in self.headline:
            return self.headline.partition(self.highlight)
        return self.headline, '', ''

    @property
    def phone_digits(self):
        return phone_digits(self.phone)

    @property
    def instagram_name(self):
        return '@' + self.instagram.split('?')[0].rstrip('/').rsplit('/', 1)[-1].lstrip('@')
