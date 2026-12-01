from django.urls import path

from . import views


app_name = "library"

urlpatterns = [
    path("", views.index, name="index"),
    path("account/", views.account, name="account"),
    path(
        "loans/history/",
        views.circulation_history,
        name="circulation_history",
    ),
    path("reports/", views.reports, name="reports"),
    path("reports/loans.csv", views.export_loans_csv, name="export_loans_csv"),
    path("copies/labels/", views.copy_labels, name="copy_labels"),
    path(
        "copies/<int:copy_id>/label/",
        views.copy_label,
        name="copy_label",
    ),
    path(
        "books/<int:book_id>/",
        views.book_detail,
        name="book_detail",
    ),
    path(
        "books/<int:book_id>/reserve/",
        views.reserve,
        name="reserve",
    ),
    path(
        "reservations/<int:reservation_id>/cancel/",
        views.cancel_reservation,
        name="cancel_reservation",
    ),
    path("categories/create/", views.create_category, name="create_category"),
    path("books/create/", views.create_book, name="create_book"),
    path("copies/create/", views.add_copy, name="add_copy"),
    path("policy/update/", views.update_policy, name="update_policy"),
    path("checkout/", views.checkout, name="checkout"),
    path("loans/<int:loan_id>/renew/", views.renew, name="renew"),
    path("loans/<int:loan_id>/return/", views.checkin, name="checkin"),
    path(
        "fines/<int:fine_id>/record/",
        views.fine_transaction,
        name="fine_transaction",
    ),
    path(
        "fines/transactions/<int:transaction_id>/receipt/",
        views.fine_receipt,
        name="fine_receipt",
    ),
]
