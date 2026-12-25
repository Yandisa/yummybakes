from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from django.views.generic import TemplateView, RedirectView
from main import dashboard, views


urlpatterns = [
    # Admin Panel
    path('admin/', admin.site.urls),

    # Favicon (fixes 500 error)
    path('favicon.ico', RedirectView.as_view(url='/static/images/favicon.ico', permanent=True)),

    # Installable app (PWA)
    path('manifest.webmanifest', views.manifest, name='manifest'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('offline/', views.offline, name='offline'),

    # Staff dashboard
    path('dashboard/', dashboard.overview, name='dashboard'),
    path('dashboard/orders/', dashboard.orders, name='dashboard_orders'),
    path('dashboard/orders/<int:pk>/', dashboard.order_detail, name='dashboard_order'),
    path('dashboard/photos/', dashboard.photos, name='dashboard_photos'),
    path('dashboard/photos/upload/', dashboard.upload, name='dashboard_upload'),
    path('dashboard/reviews/', dashboard.reviews, name='dashboard_reviews'),
    path('dashboard/offers/', dashboard.offers, name='dashboard_offers'),
    path('dashboard/categories/', dashboard.categories, name='dashboard_categories'),
    path('dashboard/faqs/', dashboard.faqs, name='dashboard_faqs'),
    path('dashboard/website/', dashboard.website, name='dashboard_website'),
    path('dashboard/staff/', dashboard.staff, name='dashboard_staff'),
    path('dashboard/staff/new/', dashboard.staff_form, name='dashboard_staff_new'),
    path('dashboard/staff/<int:pk>/', dashboard.staff_form, name='dashboard_staff_edit'),
    path('dashboard/password/', dashboard.password, name='dashboard_password'),
    path('dashboard/more/', dashboard.more, name='dashboard_more'),
    path('dashboard/prices/', dashboard.prices, name='dashboard_prices'),
    path('dashboard/<str:section>/add/', dashboard.add, name='dashboard_add'),
    path('dashboard/<str:section>/<int:pk>/edit/', dashboard.edit, name='dashboard_edit'),
    path('dashboard/<str:section>/<int:pk>/delete/', dashboard.delete, name='dashboard_delete'),
    path('dashboard/<str:section>/<int:pk>/toggle/', dashboard.toggle, name='dashboard_toggle'),
    path('dashboard/<str:section>/<int:pk>/move/', dashboard.move, name='dashboard_move'),

    # Core Pages
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('menu/', views.menu, name='menu'),
    path('menu/<str:category>/', views.menu_category, name='menu_category'),

    # Gallery & Reviews
    path('gallery/', views.gallery, name='gallery'),
    path('testimonials/', views.testimonials, name='testimonials'),

    # Order Flow
    path('order/', views.order, name='order'),
    path('thank-you/<int:order_id>/', views.thank_you, name='thank_you'),

    # Support Pages
    path('contact/', views.contact, name='contact'),
    path('faq/', views.faq, name='faq'),

    # User Authentication
    path('accounts/login/', auth_views.LoginView.as_view(
        template_name='registration/login.html',
        redirect_authenticated_user=True
    ), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(
        next_page='home',
        template_name='registration/logged_out.html'
    ), name='logout'),

    # Google Site Verification
    path('google531f105f9bd65559.html',
         TemplateView.as_view(template_name="google531f105f9bd65559.html")),
]

# Custom error handlers
handler404 = 'main.views.handler404'
handler500 = 'main.views.handler500'
handler403 = 'main.views.permission_denied'

# Static & Media files configuration
if settings.DEBUG:
    try:
        import debug_toolbar
        urlpatterns += [path('__debug__/', include('debug_toolbar.urls'))]
    except ImportError:
        pass

# Always serve media via protected view (works in both DEBUG=True and False)
urlpatterns += [path('media/<path:path>', views.serve_protected_media, name='serve_media')]
urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
