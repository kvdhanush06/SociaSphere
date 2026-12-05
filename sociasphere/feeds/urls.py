from django.urls import path

from . import views

app_name = 'feeds'

urlpatterns = [
    path('', views.home, name='home'),
    path('explore/', views.explore, name='explore'),
    path('trending/', views.trending, name='trending'),
    path('recommended/', views.recommended, name='recommended'),
    path('personalized/', views.personalized, name='personalized'),
]
