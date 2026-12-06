import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.process_sumup_images import (  # noqa: E402
    CatalogImageError,
    process_catalog,
    sumup_source_url,
)


class SumUpImageProcessingTests(unittest.TestCase):
    def test_composes_once_per_source_and_preserves_manual_rows_and_source_urls(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            catalog_path = root / "catalog.json"
            background_path = root / "background.png"
            assets_dir = root / "assets"
            source_url = "https://images.sumup.com/img_shared"
            manual_product = {
                "name": "Produit manuel",
                "image": "https://example.test/manual.jpg",
                "price": 4.5,
            }
            rows = [
                {
                    "name": "Produit SumUp A",
                    "sumupItemId": "item-a",
                    "sumupVariantId": "variant-a",
                    "price": 12.5,
                    "quantity": 3,
                    "visibleOnline": True,
                    "image": source_url,
                    "images": [source_url],
                },
                {
                    "name": "Produit SumUp B",
                    "sumupItemId": "item-b",
                    "sumupVariantId": "variant-b",
                    "price": 14.5,
                    "quantity": 0,
                    "visibleOnline": True,
                    "image": source_url,
                    "images": [source_url],
                },
                {
                    "name": "Produit SumUp masqué",
                    "sumupItemId": "item-hidden",
                    "visibleOnline": False,
                    "image": "assets/catalogue-produits/ancienne-composition.webp",
                    "images": [source_url],
                },
                manual_product,
            ]
            catalog_path.write_text(json.dumps(rows), encoding="utf-8")
            Image.new("RGB", (30, 20), "black").save(background_path)
            calls = []

            def fake_processor(url, background, destination, session):
                calls.append((url, session))
                Image.new("RGB", (30, 30), "red").save(
                    destination, format="WEBP", quality=95
                )

            result = process_catalog(
                catalog_path,
                background_path,
                assets_dir,
                "assets/catalogue-produits",
                image_processor=fake_processor,
            )

            self.assertEqual(result, (1, 1, 0))
            self.assertEqual(len(calls), 1)
            processed = json.loads(catalog_path.read_text(encoding="utf-8"))
            self.assertEqual(processed[0]["image"], processed[1]["image"])
            self.assertTrue(processed[0]["image"].startswith("assets/catalogue-produits/"))
            self.assertEqual(processed[0]["images"], [source_url])
            self.assertEqual(processed[0]["sumupVariantId"], "variant-a")
            self.assertEqual(processed[0]["price"], 12.5)
            self.assertEqual(processed[1]["quantity"], 0)
            self.assertEqual(processed[2]["image"], source_url)
            self.assertEqual(processed[3], manual_product)
            self.assertEqual(len(list(assets_dir.glob("*.webp"))), 1)

            second_result = process_catalog(
                catalog_path,
                background_path,
                assets_dir,
                "assets/catalogue-produits",
                image_processor=fake_processor,
            )
            self.assertEqual(second_result, (1, 0, 1))
            self.assertEqual(len(calls), 1)

    def test_rejects_non_sumup_urls_for_sumup_products(self):
        with self.assertRaises(CatalogImageError):
            sumup_source_url(
                {
                    "sumupItemId": "item-a",
                    "visibleOnline": True,
                    "image": "https://example.test/untrusted.jpg",
                },
                "assets/catalogue-produits",
            )

    def test_fails_when_a_visible_sumup_product_has_no_source_image(self):
        with self.assertRaises(CatalogImageError):
            sumup_source_url(
                {
                    "sumupItemId": "item-a",
                    "visibleOnline": True,
                    "image": "",
                    "images": [],
                },
                "assets/catalogue-produits",
            )


if __name__ == "__main__":
    unittest.main()
