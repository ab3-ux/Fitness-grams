import csv
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
IMPORTER = ROOT / "scripts" / "import-sumup-csv.py"
REQUIRED_HEADERS = (
    "Item name",
    "Variations",
    "Option set 1",
    "Option 1",
    "Option set 2",
    "Option 2",
    "Option set 3",
    "Option 3",
    "Option set 4",
    "Option 4",
    "Is variation visible? (Yes/No)",
    "Price",
    "Cost price",
    "Variable price? (Yes/No)",
    "Tax rate (%)",
    "On sale in Online Store?",
    "Regular price (before sale)",
    "Set up different prices and VAT for takeaway",
    "Takeaway price",
    "Takeaway tax rate",
    "Unit",
    "Track inventory? (Yes/No)",
    "Quantity",
    "Low stock threshold",
    "SKU",
    "Barcode",
    "Modifiers",
    "Description (Online Store and Invoices only)",
    "Category",
    "Display item at Checkout? (Yes/No)",
    "Display colour in POS checkout",
    "Image 1",
    "Image 2",
    "Image 3",
    "Image 4",
    "Image 5",
    "Image 6",
    "Display item in Online Store? (Yes/No)",
    "SEO title (Online Store only)",
    "SEO description (Online Store only)",
    "Shipping weight [kg] (Online Store only)",
    "Display service in Bookings? (Yes/No)",
    "Duration [minutes] (Bookings only)",
    "Location [business/customer] (Bookings only)",
    "Item id (Do not change)",
    "Variant id (Do not change)",
    "Image 7",
)


def csv_row(**values):
    row = {header: "" for header in REQUIRED_HEADERS}
    row.update(values)
    return row


class SumUpImportTests(unittest.TestCase):
    def write_csv(self, path, rows, headers=REQUIRED_HEADERS):
        with path.open("w", encoding="utf-8", newline="") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=headers)
            writer.writeheader()
            writer.writerows(
                {header: row.get(header, "") for header in headers}
                for row in rows
            )

    def run_import(self, csv_path, output_path):
        return subprocess.run(
            [
                "python3",
                str(IMPORTER),
                "--csv",
                str(csv_path),
                "--output",
                str(output_path),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_grouped_variants_inherit_parent_fields_and_keep_seventh_image(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            csv_path = temp_path / "source.csv"
            output_path = temp_path / "catalog.json"
            self.write_csv(
                csv_path,
                [
                    csv_row(
                        **{
                            "Item name": "Protein",
                            "Category": "Nutrition",
                            "Description (Online Store and Invoices only)": "Description",
                            "Display item in Online Store? (Yes/No)": "Yes",
                            "Track inventory? (Yes/No)": "Yes",
                            "Item id (Do not change)": "item-1",
                            "Image 1": "https://example.test/one.jpg",
                            "Image 7": "https://example.test/seven.jpg",
                        }
                    ),
                    csv_row(
                        Variations="Vanille",
                        Price="12.50",
                        Quantity="3",
                        SKU="SKU-1",
                        **{"Variant id (Do not change)": "variant-1"},
                    ),
                    csv_row(
                        Variations="Chocolat",
                        Price="13.00",
                        Quantity="0",
                        SKU="SKU-2",
                        **{"Variant id (Do not change)": "variant-2"},
                    ),
                ],
            )

            result = self.run_import(csv_path, output_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(len(catalog), 2)
            self.assertEqual([item["name"] for item in catalog], ["Protein", "Protein"])
            self.assertEqual([item["sumupItemId"] for item in catalog], ["item-1", "item-1"])
            self.assertEqual([item["visibleOnline"] for item in catalog], [True, True])
            self.assertEqual([item["quantity"] for item in catalog], [3, 0])
            self.assertEqual(catalog[0]["category"], "Nutrition")
            self.assertEqual(catalog[0]["description"], "Description")
            self.assertEqual(catalog[0]["images"][-1], "https://example.test/seven.jpg")
            self.assertEqual(catalog[0]["variations"], "Vanille")

    def test_seventh_image_header_is_optional_for_older_exports(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            csv_path = temp_path / "source.csv"
            output_path = temp_path / "catalog.json"
            headers = tuple(header for header in REQUIRED_HEADERS if header != "Image 7")
            self.write_csv(
                csv_path,
                [
                    csv_row(
                        **{
                            "Item name": "Protein",
                            "Display item in Online Store? (Yes/No)": "Yes",
                            "Item id (Do not change)": "item-1",
                        }
                    )
                ],
                headers=headers,
            )

            result = self.run_import(csv_path, output_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(len(catalog[0]["images"]), 7)
            self.assertIsNone(catalog[0]["images"][-1])

    def test_unpriced_standalone_item_is_not_treated_as_a_group_header(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            csv_path = temp_path / "source.csv"
            output_path = temp_path / "catalog.json"
            self.write_csv(
                csv_path,
                [
                    csv_row(
                        **{
                            "Item name": "Service",
                            "Display item in Online Store? (Yes/No)": "Yes",
                            "Item id (Do not change)": "item-service",
                        }
                    )
                ],
            )

            result = self.run_import(csv_path, output_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(len(catalog), 1)
            self.assertEqual(catalog[0]["name"], "Service")
            self.assertIsNone(catalog[0]["price"])

    def test_manual_products_survive_import_while_old_sumup_products_are_replaced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            csv_path = temp_path / "source.csv"
            output_path = temp_path / "catalog.json"
            self.write_csv(
                csv_path,
                [
                    csv_row(
                        **{
                            "Item name": "Protein",
                            "Display item in Online Store? (Yes/No)": "Yes",
                            "Item id (Do not change)": "item-1",
                        }
                    )
                ],
            )
            manual_product = {"name": "Produit manuel", "price": 4.5}
            output_path.write_text(
                json.dumps(
                    [
                        {"name": "Ancien SumUp", "sumupItemId": "old-item"},
                        manual_product,
                    ]
                ),
                encoding="utf-8",
            )

            result = self.run_import(csv_path, output_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual([item["name"] for item in catalog], ["Protein", "Produit manuel"])
            self.assertEqual(catalog[1], manual_product)
            self.assertIn("1 produits manuels conservés", result.stdout)


if __name__ == "__main__":
    unittest.main()
