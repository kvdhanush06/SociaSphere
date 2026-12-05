from django.urls import path

from . import views

app_name = 'privacy'

urlpatterns = [
    path('export/', views.export, name='export'),
    path('delete/', views.delete_account, name='delete'),
    path('delete/cancel/', views.cancel_deletion, name='cancel_deletion'),
]