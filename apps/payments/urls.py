from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.PaymentList.as_view(), name="payment_list"),
    path("pay/<int:pk>/", v.PayView.as_view(), name="session_pay"),
    path("invoices/", v.InvoiceList.as_view(), name="invoice_list"),
    path("invoices/<int:pk>/", v.InvoiceDetail.as_view(), name="invoice_detail"),
]
