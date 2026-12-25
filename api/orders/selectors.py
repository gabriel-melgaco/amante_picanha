from django.db.models import Count, Prefetch

from .models import Order, OrderItem, OrderItemComponent, OrderOperation


def order_list_queryset():
    return Order.objects.annotate(item_count=Count("items"))


def _detail_queryset(queryset):
    components = Prefetch(
        "components",
        queryset=OrderItemComponent.objects.order_by("pk"),
    )
    items = Prefetch(
        "items",
        queryset=OrderItem.objects.select_related("variant__image").prefetch_related(components).order_by(
            "sort_order", "pk"
        ),
    )
    return queryset.prefetch_related(items)


def owned_order_detail(user, order_id):
    return (
        _detail_queryset(Order.objects.filter(pk=order_id, user_id=user.pk))
        .first()
    )


def admin_order_detail(order_id):
    return _detail_queryset(Order.objects.filter(pk=order_id)).first()


def operation_snapshot(user, operation_id):
    return (
        OrderOperation.objects.filter(
            user_id=user.pk, operation_id=operation_id
        )
        .values("status", "order_id")
        .first()
    )
