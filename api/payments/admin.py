from django.contrib import admin

from .models import PaymentAttempt, PaymentIncident, PaymentSettings, PaymentWebhookEvent


@admin.register(PaymentSettings)
class PaymentSettingsAdmin(admin.ModelAdmin):
    fields = (
        "card_enabled",
        "pix_enabled",
        "pix_discount_percent",
        "max_installments",
        "seller_absorbs_installments",
        "store_surcharge_enabled",
        "version",
        "created_at",
        "updated_at",
    )
    readonly_fields = fields
    list_display = (
        "card_enabled",
        "pix_enabled",
        "pix_discount_percent",
        "max_installments",
        "seller_absorbs_installments",
        "store_surcharge_enabled",
        "version",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    fields = (
        "id",
        "order",
        "method",
        "status",
        "installments",
        "base_amount",
        "rate_percent",
        "surcharge_amount",
        "total_amount",
        "installment_amount",
        "environment",
        "provider_order_id",
        "provider_transaction_id",
        "failure_code",
        "reconcile_attempts",
        "created_at",
        "updated_at",
        "approved_at",
        "hold_expires_at",
    )
    readonly_fields = fields
    list_display = (
        "id",
        "order",
        "method",
        "status",
        "total_amount",
        "installments",
        "environment",
        "created_at",
    )
    list_filter = ("method", "status", "environment")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentIncident)
class PaymentIncidentAdmin(admin.ModelAdmin):
    fields = (
        "id",
        "order",
        "attempt",
        "kind",
        "detail_code",
        "status",
        "evidence",
        "created_at",
        "resolved_at",
    )
    readonly_fields = fields
    list_display = (
        "kind",
        "order",
        "detail_code",
        "status",
        "created_at",
    )
    list_filter = ("kind", "status")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(admin.ModelAdmin):
    fields = (
        "id",
        "provider_order_id",
        "external_reference",
        "action",
        "provider_status",
        "provider_status_detail",
        "status",
        "attempts",
        "last_error_code",
        "received_at",
        "processed_at",
    )
    readonly_fields = fields
    list_display = (
        "provider_order_id",
        "action",
        "provider_status",
        "status",
        "received_at",
    )
    list_filter = ("status", "action")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
