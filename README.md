# DineTrack: restaurant demand forecasting and inventory

DineTrack forecasts how much of each dish a restaurant will sell over the next 7 days. It then turns that forecast into ingredient demand, stock alerts, purchase orders and waste warnings.

The project has two parts:

| Folder | What it is |
|---|---|
| [`new_backend/`](new_backend/) | FastAPI + pandas + statsmodels (ARIMA) API |
| [`DineTrack/`](DineTrack/) | React 18 + Vite dashboard (Recharts, lucide-react) |

## Running it

You need Python 3.12 and Node 22 (other recent versions are likely fine).

**1. Backend** (http://localhost:8000):

```bash
cd new_backend
pip install -r requirements.txt
python -m uvicorn app:app --port 8000
```

On startup the backend fits an ARIMA model for every menu item. Wait for `Application startup complete` (a few seconds) before opening the dashboard. Interactive API docs are at http://localhost:8000/docs.

**2. Frontend** (http://localhost:5173):

```bash
cd DineTrack
npm install
npm run dev
```

The backend only accepts browser requests from `http://localhost:5173` and `http://localhost:3000` (CORS). If Vite picks a different port because 5173 is busy, free the port, or add the new origin in [`app.py`](new_backend/app.py). To point the frontend at a backend elsewhere, set `VITE_API_URL` before `npm run dev`.

## Using it on a phone (iPhone app)

DineTrack installs as a home-screen app (a PWA). The phone talks to the backend on your laptop, so both must be on the **same Wi-Fi**. A phone hotspot with the laptop connected to it works too.

1. Start the backend so it listens on the network:
   ```bash
   cd new_backend
   python -m uvicorn app:app --host 0.0.0.0 --port 8000
   ```
2. Start the frontend with `npm run dev` in `DineTrack/`. `vite.config.js` already listens on the network. Vite prints a `Network:` address such as `http://192.168.0.12:5173`.
3. On the iPhone, open that address in **Safari** → **Share** → **Add to Home Screen**. DineTrack opens full-screen with its own icon.

The frontend calls the backend on the same host it was loaded from, on port 8000. The backend allows private network addresses (192.168.x.x, 10.x.x.x, 172.16–31.x.x) through CORS. If the phone can't connect, Windows Firewall is the usual cause: allow Python and Node.js when Windows asks, or set the Wi-Fi to a Private network. The laptop's IP can change when you join a different network; if it does, open the new address and add it to the home screen again.

## Signing in

Every API route except sign-in, sign-up and the upload templates needs a signed-in user.

| Account | Email | Password | What it opens |
|---|---|---|---|
| AJ Fast Food (built in) | `admin@ajfastfood.com` | `ajfastfood123` | The live dashboard on the data in `new_backend/data/` |
| Any new sign-up | your email | your password (6+ characters) | An empty workspace with the same pages |

The built-in account is created on first start. To use different credentials, set `DINETRACK_DEMO_EMAIL` and `DINETRACK_DEMO_PASSWORD` before the **first** start, before `users.json` exists. Change them before you show this to anyone outside the project.

### Where accounts and their data are stored

| What | Where | Notes |
|---|---|---|
| Accounts | `new_backend/data/users.json` | Email, name, restaurant name, workspace, salt, PBKDF2-SHA256 password hash (200,000 iterations), created-at time. Plain-text passwords are never stored. |
| Token signing secret | `new_backend/data/.auth_secret` | Generated on first start. Login tokens are HMAC-signed and last 7 days. Deleting this file signs everyone out. |
| AJ Fast Food data | `new_backend/data/*.csv`, `settings.json` | The built-in restaurant. |
| Each new account's data | `new_backend/data/workspaces/<id>/` | `<id>` is the first 16 hex characters of the SHA-256 of the account's email. It holds the same file names as AJ's data, plus that account's `settings.json`. |

`users.json`, `.auth_secret` and `workspaces/` are in `.gitignore`, so accounts and uploaded data are never committed. There is no admin page: to remove an account, stop the backend, delete its entry from `users.json` and its `workspaces/<id>/` folder, then restart.

## Dashboard pages

- **Overview**: KPIs, actual-vs-predicted accuracy chart, critical stock, top forecast items, waste watch. New workspaces also show a setup checklist.
- **Point of Sale**: ring up orders. Each sale deducts recipe ingredients from inventory and is added to the sales history and sales log.
- **Sales Log**: orders rung up through POS.
- **Inventory**: stock, 7-day ingredient demand, days of stock, status (critical, low, normal, overstocked), suggested order.
- **Demand Forecast**: 7-day forecast with KPIs, a daily demand chart (weekends highlighted), top items, the backtest accuracy, and an item × day table.
- **Purchase Orders**: ingredients below their maintained level (the reorder point). See [Ordering from the supplier](#ordering-from-the-supplier).
- **Waste Control**: perishables with more stock than the next 7 days will use, with suggestions for using them up and a disposal route (compost for gardening, or donate).
- **Settings**: restaurant name, lead time, safety stock, status thresholds, supplier name and email, order threshold, auto-refresh.

## Ordering from the supplier

1. Every ingredient below its reorder point goes on the **to-be-ordered** list with a suggested quantity, rounded up to 0.1 kg / L or whole pieces.
2. The page adds up the shortfall across all of those items, in kg, litres and pieces (grams and ml are divided by 1000). Once it reaches the **order threshold** (default 10, set in Settings), the order is marked ready and a notification appears. You can still order before that, for example for critical items.
3. You review the draft: edit any quantity, or remove items (removed items stay on the list for next time). Critical items are flagged as URGENT. Nothing is sent until you confirm.
4. On confirm, the backend emails the order to the supplier set in Settings, with a reply-to of your sign-in email. The items move to **On order** and leave the list. If the email fails, nothing is saved and the items stay listed.
5. When the stock arrives, **Mark delivered** adds the ordered quantities to inventory. **Cancel** puts the items back on the list. It does not email the supplier.
6. 6. Smart demand forecasting
- Analyse historical ingredient consumption.
- Predict how much stock will be required over the next 7, 15, or 30 days.
7. Supplier management
- Maintain multiple suppliers for different ingredients.
- Store supplier name, email, contact number, pricing and delivery time.
- Allow users to select a preferred supplier for each ingredient.

Orders are saved in `purchase_orders.json` in each workspace's data folder.

**Email setup.** The backend sends through SMTP using environment variables, so no password is stored in the repo. For Gmail, turn on 2-step verification, create an App Password (Google account → Security → App passwords), and set these before starting the backend:

```powershell
$env:SMTP_USER = "your.address@gmail.com"
$env:SMTP_PASSWORD = "the 16-character app password"
python -m uvicorn app:app --port 8000
```

For other providers, also set `SMTP_HOST` and `SMTP_PORT` (default `smtp.gmail.com`, `587`, STARTTLS). `SMTP_FROM` overrides the sender address. Without these variables, sending an order shows an error and nothing is ordered.

## Uploading data

New accounts upload CSV or Excel (`.xlsx`) files in the **Upload your data** pop-up. It opens right after sign-up, and from **Settings → Your data** or the setup checklist on Overview. The built-in AJ Fast Food account has no upload button, so its demo data can't be overwritten by accident. The API still accepts uploads for it. Each upload recalculates the forecast, accuracy, stock status, orders and waste. Each card has a **Template** button with the expected columns. Column names are not case-sensitive.

| Dataset | Required columns | Optional columns |
|---|---|---|
| Menu & recipes | `item`, `ingredient`, `grams_per_serving`, `Unit` | `ShelfLifeDays`, `Storage` |
| Kitchen inventory | `Ingredient`, `Unit`, `Current_Inventory` | `Average_Daily_Usage`, `Target_Stock_Days`, `Category` (`Perishable` enables waste tracking) |
| Sales history | `Date`, `Item`, `Size` (`Half`, `Medium` or `Large`), `Quantity_Sold`, `Unit_Price` | `Total_Sales`, `Day` and `Month` are worked out automatically |

- Recipes describe a **Half** (base) serving. Medium counts as 1.35× and Large as 1.75×.
- The POS menu lists dishes that appear in the menu file, priced from the sales file, so it needs both.
- Sales uploads can **replace** the history or **add to** it.
- Uploading overwrites the current file. The previous version is kept next to it as `<file>.upload-backup`, one version only.

## How the numbers are produced

1. **Forecast** ([`forecasting.py`](new_backend/services/forecasting.py)): converts sales to base servings and fits ARIMA(2,1,2) per item on the daily series. Missing days count as zero sales. It forecasts 7 days ahead, and falls back to a 7-day average when an item has under 15 days of history or ARIMA fails.
   - **Calendar-aware:** plain ARIMA flattens out after a few days, so it misses weekends and festivals. Festival dates come from [`festival_calendar.csv`](new_backend/data/festival_calendar.csv), a local file you edit by hand. The model learns two things from past sales: a day-of-week factor (about 1.2× on Saturday and 1.3× on Sunday in this data), and a festival uplift, which is how much busier past festival days were than the same weekday in the 4 weeks before (about 1.4×). Sales are divided by these factors before ARIMA is fitted, and the forecast is multiplied back, so predicted demand rises on weekends and calendar festivals. In the backtest, these factors are learned only from the days before the holdout window.
2. **Accuracy** ([`accuracy.py`](new_backend/services/accuracy.py)): holds out the last 15 days, forecasts them from the history before, and compares total predicted volume with actual volume per item (a WAPE-style score). The overall score is weighted by each item's sales.
   - The predicted lines on the charts are the raw model forecast, the same numbers the accuracy score is computed from.
3. **Inventory** ([`inventory.py`](new_backend/services/inventory.py)): forecast × recipe gives 7-day ingredient demand. That gives days of stock, a reorder point (lead time + safety stock) and a suggested order.
4. **Waste** ([`waste.py`](new_backend/services/waste.py)): a perishable with excess stock after 7 days of demand is medium risk. If the excess exceeds the 7-day usage, it is high risk.

[`workspace.py`](new_backend/services/workspace.py) runs this pipeline for one restaurant's folder of files. [`app.py`](new_backend/app.py) picks the workspace for the signed-in account.

## About the AJ Fast Food data

- `two_month_sales_data.csv` holds real sales from **1 Mar to 13 Sep 2026**. The raw monthly exports are in [`new_backend/new data/`](new_backend/new%20data/).
- **14 Sep to 3 Dec 2026 is generated**, by [`scripts/generate_recent_sales.py`](new_backend/scripts/generate_recent_sales.py). Each generated day copies a real day from the same weekday, with demand spikes added:
  - weekends: ×1.15 on top of the existing weekend lift
  - Gandhi Jayanti, 2 Oct: ×1.35
  - Dussehra, 20 Oct: ×1.8
  - Karwa Chauth, 29 Oct: ×1.6
  - Diwali, 8 Nov: ×1.4
  - Bhai Dooj, 11 Nov: ×1.3
  - Guru Nanak Jayanti, 24 Nov: ×1.25
- The history ends on 3 Dec, so the 7-day forecast covers **4 to 10 Dec 2026**. The 15-day accuracy window is **19 Nov to 3 Dec**, so the reported ~89% accuracy is measured on generated data, not on real sales. Say so wherever the number is presented.
- To regenerate, run `python scripts/generate_recent_sales.py` from `new_backend/`. It rebuilds everything after 13 Sep from the real data.

## Folder layout

```text
.
├── DineTrack/                 React dashboard
│   ├── src/App.jsx            all pages and components
│   ├── src/styles.css         theme (dark and light) and layout
│   └── src/main.jsx
└── new_backend/
    ├── app.py                 FastAPI routes, auth, workspace lookup
    ├── requirements.txt
    ├── services/              forecasting, accuracy, inventory, waste, pos, settings, auth, workspace
    ├── scripts/               generate_recent_sales.py
    ├── new data/              raw monthly sales exports (.xlsx)
    └── data/
        ├── two_month_sales_data.csv       AJ sales history
        ├── current_kitchen_inventory.csv  AJ stock (POS sales change it)
        ├── menu_ingredient_level.csv      AJ recipes
        ├── pos_sales_log.csv              AJ POS orders
        ├── settings.json                  AJ settings
        ├── users.json, .auth_secret       accounts (not committed)
        └── workspaces/<id>/               other accounts' data (not committed)
```
