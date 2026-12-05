from django.urls import path

from . import views

app_name = 'graphs'

urlpatterns = [
    path('follow/<int:pk>/', views.follow_view, name='follow'),
    path('unfollow/<int:pk>/', views.unfollow_view, name='unfollow'),
    path('block/<int:pk>/', views.block_view, name='block'),
    path('unblock/<int:pk>/', views.unblock_view, name='unblock'),
    path('mute/<int:pk>/', views.mute_view, name='mute'),
    path('unmute/<int:pk>/', views.unmute_view, name='unmute'),
    path('restrict/<int:pk>/', views.restrict_view, name='restrict'),
    path('unrestrict/<int:pk>/', views.unrestrict_view, name='unrestrict'),
    path('close-friends/add/<int:pk>/', views.close_friend_add_view, name='close_friend_add'),
    path('close-friends/remove/<int:pk>/', views.close_friend_remove_view, name='close_friend_remove'),
    path('relationships/', views.relationships_page, name='relationships'),
    path('requests/', views.requests_page, name='requests'),
    path('requests/<int:pk>/accept/', views.accept_request_view, name='accept_request'),
    path('requests/<int:pk>/decline/', views.decline_request_view, name='decline_request'),
]
