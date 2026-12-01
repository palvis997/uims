from django.urls import path

from . import views


app_name = "timetable"

urlpatterns = [
    path("", views.index, name="index"),
    path("rooms/create/", views.create_room, name="create_room"),
    path("slots/create/", views.create_slot, name="create_slot"),
    path("slots/<int:slot_id>/update/", views.update_slot, name="update_slot"),
    path("slots/<int:slot_id>/cancel/", views.cancel_slot, name="cancel_slot"),
]
