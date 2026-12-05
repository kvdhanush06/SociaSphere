from django.urls import path

from . import views

app_name = 'moderation'

urlpatterns = [
    path('report/', views.report_target, name='report'),
    path('panel/', views.panel, name='panel'),
    path('appeals/', views.my_appeals, name='my_appeals'),
    path('appeals/submit/', views.submit_appeal, name='appeal_submit'),
    path('panel/appeals/', views.appeals_panel, name='appeals_panel'),
    path('panel/appeals/<int:pk>/review/', views.review_appeal, name='appeal_review'),
    path('panel/<int:pk>/act/', views.act, name='act'),
    path('panel/<int:pk>/suspend-days/', views.act_suspend_days, name='suspend_days'),
    path('suspend/<int:pk>/', views.direct_suspend, name='suspend'),
    path('unsuspend/<int:pk>/', views.direct_unsuspend, name='unsuspend'),
]
