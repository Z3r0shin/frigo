from django.urls import path, re_path

from . import views

urlpatterns = [
    path("notes/", views.NoteList.as_view()),
    path("notes/<uuid:public_id>/", views.NoteDetail.as_view()),
    path("notes/<uuid:public_id>/retirer/", views.NoteWithdraw.as_view()),
    path("notes/<uuid:public_id>/repondre/", views.NoteAnswer.as_view()),
    path("notes/<uuid:public_id>/daccord/", views.NoteDaccord.as_view()),
    path("notes/<uuid:public_id>/redemander/", views.NoteReask.as_view()),
    path("notes/<uuid:public_id>/bloquer/", views.NoteBlock.as_view()),
    path("notes/<uuid:public_id>/commenter/", views.NoteComment.as_view()),
    path("elements/<int:pk>/cocher/", views.ItemTick.as_view()),
    path("liste/", views.ShoppingList.as_view()),
    path("liste/acheter/<uuid:public_id>/", views.ShoppingBuy.as_view()),
    path("notifications/", views.NotificationList.as_view()),
    path("notifications/compte/", views.NotificationCount.as_view()),
    path("notifications/tout-lu/", views.NotificationReadAll.as_view()),
    path("notifications/<uuid:public_id>/lu/", views.NotificationRead.as_view()),
    path("push/cle/", views.PushKey.as_view()),
    path("push/abonner/", views.PushSubscribe.as_view()),
    path("compte/mot-de-passe/", views.PasswordChange.as_view()),
    path("categories/", views.CategoryList.as_view()),
    path("categories/<int:pk>/", views.CategoryDetail.as_view()),
    path("reglages/", views.SettingsView.as_view()),
    path("jetons/<int:pk>/", views.TokenView.as_view()),
    path("deblocage/<str:username>/", views.Unlock.as_view()),
    re_path(r"^.*$", views.not_found),
]
