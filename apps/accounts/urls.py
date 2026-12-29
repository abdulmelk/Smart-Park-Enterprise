from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.UserList.as_view(), name="user_list"),
    path("new/", v.UserCreate.as_view(), name="user_create"),
    path("<int:pk>/edit/", v.UserEdit.as_view(), name="user_edit"),
    path("<int:pk>/password/", v.UserPassword.as_view(), name="user_password"),
]
