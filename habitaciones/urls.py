from django.urls import path

from . import views

app_name = 'habitaciones'

urlpatterns = [
    path('', views.HabitacionListView.as_view(), name='lista'),
    path('eliminadas/', views.HabitacionEliminadasView.as_view(), name='eliminadas'),
    path('registrar/', views.HabitacionCreateView.as_view(), name='registrar'),
    path('<int:pk>/historial/', views.HabitacionHistorialView.as_view(), name='historial'),
    path('<int:pk>/editar/', views.HabitacionUpdateView.as_view(), name='editar'),
    path('<int:pk>/eliminar/', views.HabitacionDeleteView.as_view(), name='eliminar'),
    path('<int:pk>/restaurar/', views.HabitacionRestaurarView.as_view(), name='restaurar'),
]
