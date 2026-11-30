import csv
import random
import sys


def generate_invoices(count):
    filename = f"test_{count}_invoices.csv"

    headers = [
        "invoice_id",
        "customer_name",
        "customer_email",
        "business_name",
        "business_address",
        "vat_number",
        "vat_rate",
        "item_description",
        "quantity",
        "unit_price",
        "template_style",
    ]

    with open(filename, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(headers)

        for i in range(1, count + 1):
            writer.writerow([
                f"INV-{i:06d}",
                f"Customer {i}",
                f"customer{i}@example.com",
                "Example Ltd",
                "Dublin",
                "IE1234567FA",
                23,
                random.choice([
                    "Consulting",
                    "Development",
                    "Support",
                    "IT Services",
                ]),
                random.randint(1, 10),
                f"{random.uniform(10, 500):.2f}",
                "vat_invoice",
            ])

    print(f"Generated {count:,} invoices: {filename}")


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    generate_invoices(count)