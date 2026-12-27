from django.contrib import admin
from django.urls import include, path

from accounts.social import google_callback

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('allauth.headless.urls')),
    path('api/auth/google/callback/', google_callback, name='google_callback'),
    path('api/accounts/', include('accounts.urls')),
    path('api/audience/', include('analytics.urls')),
    path('api/content/', include('content.urls')),
    path('api/clients/', include('clients.urls')),
    path('api/management/clients/', include('clients.management_urls')),
    path('api/categories/', include('categories.urls')),
    path(
        'api/management/categories/',
        include('categories.management_urls'),
    ),
    path(
        'api/management/products/',
        include('products.management_urls'),
    ),
    path('api/listings/', include('listings.urls')),
    path('api/shipping/', include('shipping.urls')),
    path('api/orders/', include('orders.urls')),
    path('api/payments/', include('payments.urls')),
    path(
        'api/management/payments/',
        include('payments.management_urls'),
    ),
    path(
        'api/management/listings/',
        include('listings.management_urls'),
    ),
    path(
        'api/management/shipping/',
        include('shipping.management_urls'),
    ),
    path(
        'api/management/orders/',
        include('orders.management_urls'),
    ),
    path(
        'api/management/dashboard/',
        include('analytics.management_urls'),
    ),
    path(
        'api/management/content/',
        include('content.management_urls'),
    ),
]
