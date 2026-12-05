from django.urls import path

from . import views

app_name = 'messaging'

urlpatterns = [
    path('', views.inbox, name='inbox'),
    path('requests/', views.requests_inbox, name='requests'),
    path('search/', views.search_messages, name='search'),
    path('start/<int:pk>/', views.start_dm, name='start'),
    path('requests/<int:pk>/accept/', views.accept_request, name='accept_request'),
    path('requests/<int:pk>/decline/', views.decline_request, name='decline_request'),
    path('attachment/<int:pk>/', views.message_attachment, name='attachment'),
    path('groups/new/', views.create_group_view, name='create_group'),
    path('c/<int:pk>/', views.thread, name='thread'),
    path('c/<int:pk>/send/', views.send, name='send'),
    path('c/<int:pk>/add/', views.group_add_member, name='group_add'),
    path('c/<int:pk>/remove/<int:user_id>/', views.group_remove_member, name='group_remove'),
    path('c/<int:pk>/leave/', views.group_leave, name='group_leave'),
    path('c/<int:pk>/rename/', views.group_rename, name='group_rename'),
    path(
        'c/<int:pk>/flag/<str:flag>/',
        views.set_membership_flag,
        name='set_flag',
    ),
    path('message/<int:pk>/delete/', views.delete_message, name='delete_message'),
    path('message/<int:pk>/react/', views.react, name='react'),
]
