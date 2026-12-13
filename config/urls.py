"""URL configuration.

/            the election portal (web app: results, projector, dashboard)
/api/        the REST API (still used by the apc portal)
/admin/      Django admin
/media/      party logos
"""
from django.conf import settings
from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

urlpatterns = [
    # Browsers ask for /favicon.ico by default: answer with the APC logo.
    path('favicon.ico', RedirectView.as_view(url=static('web/img/favicon.ico'), permanent=False)),
    path('admin/', admin.site.urls),
    path('api/', include('election.urls')),
    # Party logos ship with the code (media/party_logos), so serve them in
    # production too - there is no separate file server on Vercel.
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    path('', include('web.urls')),
]
