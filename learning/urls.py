from django.urls import path
from . import views

urlpatterns = [
    path('healthz/', views.healthz, name='healthz'),
    path('', views.lesson_list, name='lesson-list'),
    path('lessons/<str:slug>/', views.lesson_detail, name='lesson-detail'),
    path('source/<path:source_path>/', views.source_redirect, name='source-redirect'),
    path('resources/<path:resource_path>', views.resource, name='resource'),
    path('accounts/signup/', views.signup, name='signup'),
    path('progress/', views.progress_page, name='progress'),
    path('exercises/<int:exercise_id>/run', views.run_exercise, name='run-exercise'),
    path('exercises/<int:exercise_id>/preview/', views.preview_exercise, name='preview-exercise'),
    path('submissions/<int:submission_id>/', views.submission_detail, name='submission-detail'),
]
