# Mini Shop – Mini E-Commerce Platform

A server-rendered online shop built with Flask for CIS 376. It started as an inherited starter application and was evolved through requirements analysis, design, implementation and testing into the platform described here.

## Features

**Customers (guest or registered)**

- Browse the catalog; search by keyword, filter by category and sort by name or price, all combined
- Product pages with stock availability
- Shopping cart with quantity rules: no negative quantities, nothing above stock, and 0 removes the item
- Guest carts live in the browser session; registered customers' carts are saved in the database
- Checkout with validation, stock checks, one-transaction order creation and duplicate-submission protection

**Registered customers**

- Register, log in and log out; the guest cart moves into the saved cart on login
- Profile view and editing (name, email, default shipping address used at checkout)
- Order history and order details
- Wishlist: add, view and remove products

**Administrators** (separate login at `/admin/login`)

- Products, stock and categories, with a confirmation step before deleting
- Customer accounts: list, create, edit, set a new password, enable/disable, delete
- Orders: list, details, and status changes limited to the approved order workflow (Pending → Processing → Shipped → Delivered, or Cancelled before shipping; cancelling returns items to stock)

**Security**: hashed and salted passwords, CSRF protection on every form, and sessions that expire after 30 minutes of inactivity.

## Technology used

- Python 3.10 or newer
- Flask for routes, sessions, and request handling
- Jinja2 for server-rendered customer and admin pages
- Tailwind CSS (browser build from a CDN) for responsive styling — no Node.js or build step
- SQLAlchemy for database access
- Pydantic for Python-based form validation
- SQLite for the quickest local setup
- MySQL for the course database
- Pytest for automated tests, and Playwright for the browser tests (uses an installed Microsoft Edge or Google Chrome)

No Docker, Node.js, npm, frontend build process, or database migration tool is required.

## Before you begin

Install these tools:

1. [Python](https://www.python.org/downloads/) 3.10 or newer.
2. [Git](https://git-scm.com/downloads).
3. A code editor such as [Visual Studio Code](https://code.visualstudio.com/).
4. MySQL Community Server when your team is ready to use MySQL. SQLite does not require a separate installation.

Check that Python and Git are available:

```bash
python --version
git --version
```

On some macOS or Linux computers, the Python command is `python3` instead of `python`. Use `python3` in every command below if that is what works on your computer.

## Quick start with SQLite

Use SQLite first if you only need to run and inspect the inherited system. SQLite stores the database in one local file and requires no database server.

### 1. Open the project directory

```bash
cd "Course-376-Mini-Shop-Project"
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate it on macOS or Linux:

```bash
source .venv/bin/activate
```

Activate it on Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

If PowerShell blocks the activation script, run this once in the same terminal and try again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

When the environment is active, your terminal normally shows `(.venv)`.

### 3. Install the Python packages

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 4. Create the tables and sample data

```bash
python seed.py
```

This creates `instance/mini_shop.db`, six sample products (one deliberately out of stock), and a development administrator.


### 5. Start the application

```bash
python app.py
```

Open these addresses:

- Storefront: <http://127.0.0.1:8000>
- Health check: <http://127.0.0.1:8000/api/health>
- Admin login: <http://127.0.0.1:8000/admin/login>

Development administrator:

```text
Username: admin
Password: changeme
```

This account is only for local development (see [Known limitations](#known-limitations)).

Customer accounts are not seeded: create one at <http://127.0.0.1:8000/register>, or as the administrator under **Customers → Create customer**.

Stop the server by pressing `Ctrl+C` in its terminal.

## Run the tests

Make sure the virtual environment is active, then run:

```bash
pytest
```

The suite covers every functional requirement, the integration checklist (INT-01 to INT-20) and the non-functional requirements that can be measured. Each test builds its own temporary database, so your local data is never touched.

`tests/test_browser.py` opens the running app in Microsoft Edge or Google Chrome to check the responsive layout at 360, 768 and 1366 px and the catalog load time. It needs one of those browsers and an internet connection (for the Tailwind stylesheet). Without them, those tests are skipped with a message rather than failing. To save a screenshot of every checked page at every width:

```bash
# Windows (cmd):          set "SCREENSHOT_DIR=screenshots" && pytest tests/test_browser.py
# Windows (PowerShell):   $env:SCREENSHOT_DIR="screenshots"; pytest tests/test_browser.py
# macOS/Linux:            SCREENSHOT_DIR=screenshots pytest tests/test_browser.py
```

## MySQL setup

SQLite is convenient for the handover analysis, but the course SRS identifies MySQL as the final database. Every team member who runs MySQL locally needs MySQL Community Server and the `mysql` command-line client.

### Windows

1. Download the MySQL Community Server MSI from the [official MySQL downloads page](https://dev.mysql.com/downloads/mysql/).
2. Run the installer.
3. Run MySQL Configurator when prompted.
4. Configure MySQL as a Windows service.
5. Set and remember the MySQL `root` password.
6. Open **MySQL Command Line Client** from the Start menu, or open a terminal where the `mysql` command is available.

### macOS

1. Download the MySQL Community Server DMG from the [official MySQL downloads page](https://dev.mysql.com/downloads/mysql/).
2. Open the DMG and run the package installer.
3. Save the temporary/root password shown by the installer.
4. Start MySQL from the MySQL pane in System Settings.

If the `mysql` command is not found, add the standard MySQL binary directory to your shell path:

```bash
echo 'export PATH="/usr/local/mysql/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

### Ubuntu or Debian Linux

```bash
sudo apt update
sudo apt install mysql-server
sudo systemctl enable --now mysql
sudo mysql_secure_installation
```

Check that the server is running:

```bash
sudo systemctl status mysql
```

### Create the course database and user

Open MySQL as an administrator:

```bash
mysql -u root -p
```

Some Linux installations use this command instead:

```bash
sudo mysql
```

Run the following SQL. You may choose a different development password, but do not use a personal password.

```sql
CREATE DATABASE mini_shop
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

CREATE USER 'mini_shop'@'localhost'
    IDENTIFIED BY 'student_db_password';

GRANT ALL PRIVILEGES ON mini_shop.*
    TO 'mini_shop'@'localhost';

FLUSH PRIVILEGES;
EXIT;
```

### Connect the application to MySQL

Copy the example environment file:

macOS or Linux:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Open `.env` and set:

```dotenv
SECRET_KEY=replace-this-with-a-long-random-value
DATABASE_URL=mysql+pymysql://mini_shop:student_db_password@localhost/mini_shop
```

The `PyMySQL` driver is already installed by `requirements.txt`. You do not need to install a separate Python database connector.

Create the MySQL tables and sample data, then start the app:

```bash
python seed.py
python app.py
```

If you receive “Access denied,” check the username and password in `.env`. If you receive “Connection refused,” make sure the MySQL server is running.

Never commit `.env`, a database file, or real passwords to GitHub.

## Resetting local data

For SQLite, stop the server, delete `instance/mini_shop.db`, and run `python seed.py` again.

Resetting MySQL deletes shared data and should only be done with your team’s agreement. Do not drop a team database just to fix one person’s setup problem.

## Changing the database schema

The team decided not to add a migration tool (backlog item PB-049, removed). Instead, a local database is recreated whenever the schema changes.

`seed.py` only creates tables that do not exist yet. It never alters an existing table, so after a model change an old `instance/mini_shop.db` keeps its old structure and the app fails with errors such as `no such column: orders.shipping_address` or `NOT NULL constraint failed`.

**A schema change** is any edit to `mini_shop/models.py` that adds, removes or renames a column, or changes a type, length, nullability, default, constraint or foreign-key rule. Adding a method or property is not a schema change.

**A new table** (a new model class) is simpler: `python seed.py` creates missing tables and keeps existing data, so only that one command is needed, without deleting the database. Mark such commits **"run seed.py"**. Until it is run, the app fails with `no such table`.

When you make a schema change:

1. Write **"requires reseed"** in the commit message and pull request, with the reason.
2. Update ER-01 and the data dictionary if they do not already describe the change.

When you pull a commit or merge a pull request marked "requires reseed", stop the server and run:

```bash
# Windows (cmd):          del instance\mini_shop.db
# Windows (PowerShell):   Remove-Item instance\mini_shop.db
# macOS/Linux:            rm instance/mini_shop.db
python seed.py
```

Automated tests are not affected: each test builds its own temporary database from the current models.

The shared MySQL database is only dropped and re-created with the team's agreement.

## How to make a code change

For each change:

1. Confirm the requirement ID, backlog item, and acceptance criteria.
2. Create a feature branch.
3. Update the database model and validation model when the feature stores or validates new data.
4. Add or edit Flask routes for the server-side behavior.
5. Add or edit Jinja templates for the customer or administrator interface.
6. Add automated tests for success, invalid input, and unauthorized access when applicable.
7. Run the complete test suite with `pytest`.
8. Open a pull request and request peer review.
9. Update the SRS, diagrams, traceability matrix, backlog, and risk records affected by the change.

Model changes that alter tables require everyone to recreate their local database; see [Changing the database schema](#changing-the-database-schema). Never reset a shared database without team approval.

## Git and teamwork rules

- Use a feature branch for each backlog item.
- Open pull requests instead of committing features directly to `main`.
- Require a teammate to review meaningful changes.
- Link requirement IDs and backlog items in commits or pull requests.
- Write tests for new or corrected behavior.
- Keep code, tests, requirements, UML, and traceability synchronized.
- Record each member’s individual contributions.

## Project structure

```text
app.py                           starts the development server
seed.py                          creates the tables and sample data
mini_shop/main.py                Flask app: configuration, shared request hooks, blueprint registration
mini_shop/helpers.py             database session, login checks, CSRF check, current cart
mini_shop/database.py            database engine and session factory
mini_shop/models.py              SQLAlchemy models (the ten ER-01 tables) and their business rules
mini_shop/schemas.py             Pydantic validation for every form
mini_shop/cart.py                cart rules: session cart, saved cart, guest-cart merge
mini_shop/catalog.py             catalog search, category filter and sorting
mini_shop/checkout.py            order creation in one database transaction
mini_shop/blueprints/            routes grouped by feature:
    catalog.py                   catalog and product pages
    cart.py                      cart
    checkout.py                  checkout, confirmation, order history and details
    account.py                   register, login, logout, profile
    wishlist.py                  wishlist
    admin.py                     admin login, products, categories (and the admin-only guard)
    admin_customers.py           admin customer management
    admin_orders.py              admin order management
templates/                       Jinja pages; templates/admin/ for the administrator pages
static/styles.css                a few project-specific styles (layout uses Tailwind classes)
tests/                           automated tests, one file per feature area, plus
    test_integration.py          cross-feature and layer-consistency checks (Integration Checklist)
    test_performance.py          catalog load time (NFR-PERF-01)
    test_browser.py              responsive layout and in-browser load time (NFR-UX-01, NFR-PERF-01)
requirements.txt                 Python packages
.env.example                     configuration example
```

Most application behavior belongs in Python. Templates display data and contain ordinary HTML forms; they do not contain business rules.

## Relationship to the design documents

In the sequence diagrams, the **Route/Controller** lifelines are the feature blueprints in `mini_shop/blueprints/` (for example, the Cart Route/Controller is `mini_shop/blueprints/cart.py`), and the **Session/Auth Helper** lifeline is `mini_shop/helpers.py`. Table and column names match ER-01 and the data dictionary; the order status rules in `OrderStatus.TRANSITIONS` (`models.py`) match STM-01.

## Known limitations

- The development defaults must be changed before any real deployment: the seeded `admin` / `changeme` account, the fallback `SECRET_KEY` (set your own in `.env`), `debug=True` in `app.py`, and `SESSION_COOKIE_SECURE=False` in `mini_shop/main.py` (set it to `True` behind HTTPS).
- The automated tests run on SQLite. The app is written to work on MySQL through `DATABASE_URL`, but the suite does not run against a MySQL server.
- Checkout is a mock: no payment is taken.
- Customers cannot reset a forgotten password themselves; an administrator can set a new one.
- A guest order is not linked to an account if the guest registers later with the same email.

## Common problems

**`python` is not recognized**  
Install Python and select the installer option that adds Python to your PATH. On macOS/Linux, try `python3`.

**`ModuleNotFoundError`**  
Activate `.venv` and run `python -m pip install -r requirements.txt`.

**The catalog is empty**  
Stop the server and run `python seed.py` using the same `.env` configuration.

**The page has no styling**  
Tailwind CSS is loaded from a CDN. Check your internet connection. Core application behavior should still work without the stylesheet.

**MySQL says access denied**  
Check the database username, password, and privileges. Confirm that `.env` contains the same values.

**MySQL connection is refused**  
Start the MySQL service and confirm it is listening on the default local port.

**Port 8000 is already in use**  
Stop the other application using the port, or run `flask --app mini_shop.main run --debug --port 8001` and open port 8001.
