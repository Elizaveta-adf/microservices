from unittest import TestCase

from fastapi import HTTPException
from pydantic import ValidationError

from main import (app, Product, require_admin, create_product, update_product, delete_product,
                  get_products, get_products_paginated, get_product_by_id)


class Catalog(TestCase):
    def test_swagger_sends_bearer_for_catalog_reads(self):
        schema = app.openapi()
        scheme = schema["components"]["securitySchemes"]["HTTPBearer"]
        self.assertEqual((scheme["type"], scheme["scheme"]), ("http", "bearer"))
        for path in ("/api/catalog/products", "/api/catalog/products/{product_id}"):
            with self.subTest(path=path):
                operation = schema["paths"][path]["get"]
                self.assertIn({"HTTPBearer": []}, operation.get("security", []))

    def test_seed_pagination_and_crud(self):
        rows = get_products()["products"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(get_products_paginated(2, 2)["products"], rows[2:4])
        with self.assertRaises(HTTPException) as denied:
            require_admin("user")
        self.assertEqual(denied.exception.status_code, 403)
        with self.assertRaises(ValidationError):
            Product(name="Шар", price="1.001")
        product = Product(name="Шар со снежинкой", price="399.95")
        pid = create_product(product)["product"]["id"]
        self.assertEqual(get_product_by_id(pid)["product"]["price"], 399.95)
        with self.assertRaises(HTTPException) as duplicate:
            create_product(product)
        self.assertEqual(duplicate.exception.status_code, 409)
        update_product(pid, Product(name="Красный шар", price=350))
        self.assertEqual(delete_product(pid)["deleted"]["name"], "Красный шар")
        with self.assertRaises(HTTPException) as missing:
            get_product_by_id(pid)
        self.assertEqual(missing.exception.status_code, 404)
