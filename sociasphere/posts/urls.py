from django.urls import path

from . import views
from .gif import gif_search

app_name = 'posts'

urlpatterns = [
    path('create/', views.create_post, name='create'),
    path('drafts/', views.my_drafts, name='drafts'),
    path('gifs/search/', gif_search, name='gif_search'),
    path('<int:pk>/', views.post_show, name='detail'),
    path('<int:pk>/edit/', views.edit_post, name='edit'),
    path('<int:pk>/delete/', views.delete_post, name='delete'),
    path('<int:pk>/like/', views.post_like, name='like'),
    path('<int:pk>/repost/', views.repost, name='repost'),
    path('<int:pk>/share/', views.share_post, name='share'),
    path('<int:pk>/pin/', views.pin_post, name='pin'),
    path('<int:pk>/poll/', views.poll_vote, name='poll_vote'),
    path('<int:pk>/images/', views.upload_post_image, name='upload_image'),
    path('<int:pk>/analytics/', views.post_analytics, name='analytics'),
    path('<int:pk>/comments/', views.comment_create, name='comment_create'),
    path('<int:pk>/publish/', views.draft_publish, name='draft_publish'),
    path('<int:pk>/history/', views.edit_history, name='history'),
    path('comments/<int:pk>/edit/', views.comment_edit, name='comment_edit'),
    path('comments/<int:pk>/delete/', views.comment_delete, name='comment_delete'),
    path('comments/<int:pk>/like/', views.comment_like, name='comment_like'),
    path('comments/<int:pk>/likes/', views.comment_likes_list, name='comment_likes'),
    path('comments/<int:pk>/approve/', views.comment_approve, name='comment_approve'),
]