from django.urls import path

from . import views

app_name = 'moderation'

urlpatterns = [
    path('report/', views.report_target, name='report'),
    path('panel/', views.panel, name='panel'),
    path('panel/<int:pk>/act/', views.act, name='act'),
    path('panel/<int:pk>/suspend-days/', views.act_suspend_days, name='suspend_days'),
    path('suspend/<int:pk>/', views.direct_suspend, name='suspend'),
    path('unsuspend/<int:pk>/', views.direct_unsuspend, name='unsuspend'),
]