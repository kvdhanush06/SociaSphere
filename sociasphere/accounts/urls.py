from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .views import SociaLoginView

app_name = 'accounts'

urlpatterns = [
    path('register/', views.register_user, name='register'),
    path('login/', SociaLoginView.as_view(), name='login'),
    path('logout/', views.logout_user, name='logout'),
    path(
        'password_reset/',
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset.html',
            email_template_name='accounts/password_reset_email.txt',
            subject_template_name='accounts/password_reset_subject.txt',
        ),
        name='password_reset',
    ),
    path(
        'password_reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset_confirm.html'
        ),
        name='password_reset_confirm',
    ),
    path(
        'password_reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset_done.html'
        ),
        name='password_reset_done',
    ),
    path(
        'password_change/',
        views.SociaPasswordChangeView.as_view(),
        name='password_change',
    ),
    path('settings/', views.settings_view, name='settings'),
    path('settings/theme/', views.set_theme, name='set_theme'),
    path('pin/', views.pin_post, name='pin_post'),
    path('feature/', views.toggle_featured, name='feature_post'),
    path('settings/sync_skills/', views.sync_skills_to_cloud, name='sync_skills'),
    path('settings/pull_skills/', views.pull_skills_from_cloud, name='pull_skills'),
    path('users/<str:username>/', views.profile_view, name='profile'),
    path('users/<str:username>/followers/', views.followers_view, name='followers'),
    path('users/<str:username>/following/', views.following_view, name='following'),
]