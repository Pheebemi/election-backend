from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = 'web'

urlpatterns = [
    path('', views.home, name='home'),
    path('present/', views.present, name='present'),
    path('present/wall/', views.present_wall, name='present_wall'),
    path('tv<int:number>', views.tv_screen, name='tv'),
    path('tv<int:number>/', views.tv_screen),
    path('ptv<int:number>', views.tv_screen, {'election': 'presidential'}, name='ptv'),
    path('ptv<int:number>/', views.tv_screen, {'election': 'presidential'}),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('print/lga/', views.print_lga, name='print_lga'),
    path('dashboard/', views.entry, name='entry'),
    path('dashboard/progress/', views.progress, name='progress'),
    path('dashboard/reports/', views.reports, name='reports'),
    path('dashboard/reports/export.<str:fmt>', views.export, name='export'),
    path('dashboard/sheets/', views.sheets, name='sheets'),
    path('sheet/<slug:slug>/<int:ward_id>/', views.sheet_file, name='sheet_file'),
    path('dashboard/overvoting/', views.overvoting, name='overvoting'),
    path('dashboard/history/', views.history, name='history'),
    path('dashboard/clerks/', views.clerks, name='clerks'),
    path('dashboard/parties/', views.parties, name='parties'),
    path('party-logo/<int:pk>/', views.party_logo, name='party_logo'),
]
