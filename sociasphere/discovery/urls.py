from django.urls import path

from . import views

app_name = 'discovery'

urlpatterns = [
    path('search/', views.search, name='search'),
    path('tags/trending/', views.trending_topics, name='trending_topics'),
    path(
        'communities/suggested/',
        views.suggested_communities,
        name='suggested_communities',
    ),
    path('tag/<str:tag>/', views.hashtag_page, name='hashtag'),
]