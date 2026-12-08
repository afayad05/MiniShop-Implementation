"""Create a small set of demonstration data.

Running it again is safe: existing categories, products and accounts are kept.
"""

import os

from sqlalchemy import select

from mini_shop.database import Base, SessionLocal, engine
from mini_shop.models import Admin, Category, Product


SAMPLE_PRODUCTS = [
    # (name, description, price, category, stock_quantity)
    ("Python Pocket Guide", "A compact reference for Python fundamentals.", "18.99", "Books", 25),
    ("Clean Code Notebook", "A dotted notebook for sketching designs and notes.", "9.50", "Books", 40),
    ("Desk Plant", "A low-maintenance plant for a study space.", "12.50", "Home", 15),
    ("Ceramic Mug", "A 350 ml mug that keeps coffee warm through a lecture.", "14.00", "Home", 30),
    ("USB-C Study Lamp", "An adjustable lamp with three brightness levels.", "27.00", "Technology", 10),
    # Deliberately out of stock so the "Out of stock" behavior can be seen (FR-CAT-06, FR-CRT-04).
    ("Wireless Earbuds", "Compact earbuds with a charging case.", "49.99", "Technology", 0),
]


def seed():
    os.makedirs("instance", exist_ok=True)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as database:
        categories = {}
        for name in ("Books", "Home", "Technology"):
            category = database.scalar(select(Category).where(Category.name == name))
            if category is None:
                category = Category(name=name)
                database.add(category)
            categories[name] = category
        database.flush()

        if database.scalar(select(Product).limit(1)) is None:
            database.add_all(
                Product(
                    name=name,
                    description=description,
                    price=price,
                    category=categories[category],
                    stock_quantity=stock,
                )
                for name, description, price, category, stock in SAMPLE_PRODUCTS
            )

        admin = database.scalar(select(Admin).where(Admin.username == "admin"))
        if admin is None:
            admin = Admin(username="admin")
            admin.set_password("changeme")
            database.add(admin)
        database.commit()

    print("Sample data created.")
    print("Development admin: admin / changeme")
    print("Change this password before using the app outside local development.")


if __name__ == "__main__":
    seed()
