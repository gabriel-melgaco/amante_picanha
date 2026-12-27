class ShippingError(Exception):
    """Base class for shipping domain refusals."""


class ShippingValidationError(ShippingError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid shipping data.")


class ShippingNotFound(ShippingError):
    pass


class ShippingConflict(ShippingError):
    def __init__(self, code, detail):
        self.code = code
        self.detail = detail
        super().__init__(detail)


class MelhorEnvioDomainError(ShippingError):
    def __init__(
        self,
        code,
        detail=None,
        *,
        status=409,
        retry_after_seconds=None,
        http_status=None,
        validation_fields=(),
    ):
        self.code = code
        self.status = status
        self.detail = detail or code
        self.retry_after_seconds = retry_after_seconds
        self.http_status = http_status
        self.validation_fields = tuple(validation_fields)
        super().__init__(self.detail)


class ShippingQuoteRateLimited(ShippingError):
    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__("shipping quote rate limited")
