from django.urls import path

from . import views

urlpatterns = [
    path("", views.order_list, name="order_list"),
    path("neu/", views.order_create, name="order_create"),
    path("<int:pk>/", views.order_detail, name="order_detail"),
    path("<int:pk>/bearbeiten/", views.order_edit, name="order_edit"),
    path("<int:pk>/liefern/", views.delivery_create, name="delivery_create"),
    path("<int:pk>/erledigt/", views.order_close, name="order_close"),
    path("<int:pk>/stornieren/", views.order_cancel, name="order_cancel"),
    path("<int:pk>/oeffnen/", views.order_reopen, name="order_reopen"),
    path("<int:pk>/nicht-wiederholen/", views.order_stop_repeat, name="order_stop_repeat"),
    path("angebote/", views.offer_list, name="offer_list"),
    path("angebote/neu/", views.offer_create, name="offer_create"),
    path("angebote/<int:pk>/", views.offer_detail, name="offer_detail"),
    path("angebote/<int:pk>/bearbeiten/", views.offer_edit, name="offer_edit"),
    path("angebote/<int:pk>/annehmen/", views.offer_claim, name="offer_claim"),
    path("angebote/<int:pk>/zuweisen/", views.offer_assign, name="offer_assign"),
    path("angebote/<int:pk>/vergeben/", views.offer_close, name="offer_close"),
    path("angebote/<int:pk>/zurueckziehen/", views.offer_cancel, name="offer_cancel"),
    path("angebote/<int:pk>/oeffnen/", views.offer_reopen, name="offer_reopen"),
    path("angebote/annahme/<int:pk>/loeschen/", views.claim_delete, name="claim_delete"),
    path("angebote/annahme/<int:pk>/verschickt/", views.claim_sent, name="claim_sent"),
    path("unterwegs/", views.incoming_list, name="incoming_list"),
    path("rechner/", views.transport_calculator, name="transport_calculator"),
    path("transfers/", views.transfer_list, name="transfer_list"),
    path("transfers/schiffe/", views.ship_values, name="ship_values"),
    path("transfers/<int:pk>/zuordnen/", views.transfer_assign, name="transfer_assign"),
    path("lieferung/<int:pk>/loeschen/", views.delivery_delete, name="delivery_delete"),
]
