from django.urls import path

from . import views

app_name = 'communities'

urlpatterns = [
    path('', views.directory, name='directory'),
    path('new/', views.create_community, name='create'),
    path('<slug:slug>/edit/', views.edit_community, name='edit'),
    path('<slug:slug>/join/', views.join_community, name='join'),
    path('<slug:slug>/leave/', views.leave_community, name='leave'),
    path('<slug:slug>/invite/', views.invite_member, name='invite'),
    path('<slug:slug>/rules/add/', views.add_rule, name='add_rule'),
    path('<slug:slug>/rules/<int:pk>/delete/', views.delete_rule, name='delete_rule'),
    path('<slug:slug>/events/add/', views.add_event, name='add_event'),
    path('<slug:slug>/events/<int:pk>/edit/', views.edit_event, name='edit_event'),
    path('<slug:slug>/events/<int:pk>/delete/', views.delete_event, name='delete_event'),
    path('<slug:slug>/resources/add/', views.add_resource, name='add_resource'),
    path(
        '<slug:slug>/resources/<int:pk>/delete/',
        views.delete_resource,
        name='delete_resource',
    ),
    path('<slug:slug>/members/<int:pk>/role/', views.set_member_role, name='set_role'),
    path('<slug:slug>/members/<int:pk>/remove/', views.remove_member, name='remove_member'),
    path(
        '<slug:slug>/members/<int:pk>/approve/',
        views.approve_join_request,
        name='approve_join',
    ),
    path(
        '<slug:slug>/members/<int:pk>/decline/',
        views.decline_join_request,
        name='decline_join',
    ),
    path('<slug:slug>/posts/<int:pk>/remove/', views.remove_post, name='remove_post'),
    path('<slug:slug>/', views.community_detail, name='detail'),
]