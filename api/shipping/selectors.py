from .models import DispatchBox, ShippingOrigin, ShippingSettings


def current_shipping_settings():
    return ShippingSettings.objects.filter(pk=1).first()


def current_shipping_origin():
    return ShippingOrigin.objects.filter(pk=1).first()


def dispatch_boxes(*, include_inactive=True):
    queryset = DispatchBox.objects.all()
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    return queryset


def dispatch_box(box_id):
    return DispatchBox.objects.filter(pk=box_id).first()
