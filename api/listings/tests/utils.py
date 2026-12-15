from products.tests.utils import ProductsAPITestCase


class ListingsAPITestCase(ProductsAPITestCase):
    list_url = "/api/management/listings/"
    public_url = "/api/listings/"
    products_url = "/api/management/products/"

    # The inherited helpers derive from list_url, which is the listings URL
    # here, so the product image paths are spelled out again.
    def image_url(self, product_id):
        return f"{self.products_url}{product_id}/image/"

    def variant_image_url(self, product_id, variant_id):
        return f"{self.products_url}{product_id}/variants/{variant_id}/image/"

    def listing_url(self, listing_id):
        return f"{self.list_url}{listing_id}/"

    def action_url(self, listing_id, action):
        return f"{self.listing_url(listing_id)}{action}/"

    def public_detail_url(self, slug):
        return f"{self.public_url}{slug}/"

    def draft_payload(self, product, variants=None, **extra):
        payload = {"product": product.pk}
        if variants is not None:
            payload["variants"] = [
                item if isinstance(item, dict) else {"variant": item.pk}
                for item in variants
            ]
        payload.update(extra)
        return payload
