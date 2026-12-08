"""Feature-based Flask blueprints (CMP-01, PB-048).

Each module owns the routes for one area of the application. Business rules
live in the modules one level up (cart.py, catalog.py, checkout.py, models.py);
the blueprints handle requests, validation results, messages and templates.
"""
