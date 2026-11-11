"""Turn the UCI Online Retail dataset (a real UK online shop, Dec 2010 - Dec 2011)
into AutoHeal's order format, one table per day.

Source: https://archive.ics.uci.edu/dataset/352/online+retail (free, no login)

The real data is NOT cleaned here - its problems (missing customers, duplicate
lines, negative quantities, zero prices) are exactly what AutoHeal should find.
Only the layout is changed:
  * each invoice line becomes one order row with an ID like ORD-20101201-00001
  * stock codes become product IDs P0001, P0002, ... (one per stock code)
  * cancelled invoices (number starts with "C") get status "cancelled" and a positive quantity
  * only UK, Germany and France are kept (95% of rows; the countries AutoHeal knows)
  * prices are in pounds (GBP); payment method is not recorded, so it is "unknown"
"""
import pandas as pd

GBP_PER_USD = 0.62      # about the 2011 exchange rate: 1 USD = 0.62 GBP
RATES = {"USD": 1.0, "GBP": GBP_PER_USD, "EUR": 0.72, "INR": 45.0}
COUNTRY_NAMES = {"United Kingdom": "UK", "Germany": "Germany", "France": "France"}


def load(csv_path):
    return pd.read_csv(csv_path, dtype={"InvoiceNo": str, "StockCode": str})


def convert(raw):
    """Returns (orders as text in AutoHeal's columns, plus a 'day' column; catalogue prices in USD)."""
    df = raw[raw["Country"].isin(list(COUNTRY_NAMES.keys()))].copy()
    df["StockCode"] = df["StockCode"].str.upper()           # "15056bl" and "15056BL" are the same product
    timestamps = pd.to_datetime(df["InvoiceDate"])
    df["day"] = timestamps.dt.strftime("%Y-%m-%d")

    # one product ID per stock code
    codes = sorted(df["StockCode"].unique())
    product_ids = {}
    for i in range(len(codes)):
        product_ids[codes[i]] = f"P{i + 1:04d}"

    cancelled = df["InvoiceNo"].str.startswith("C")
    quantity = df["Quantity"].copy()
    quantity[cancelled] = quantity[cancelled].abs()           # a cancellation of 6 items -> 6, status cancelled

    line_number = df.groupby("day").cumcount() + 1
    customer = pd.Series(pd.NA, index=df.index, dtype="string")
    has_customer = df["CustomerID"].notna()
    customer[has_customer] = "CUST-" + df.loc[has_customer, "CustomerID"].astype(int).astype(str).str.zfill(5)

    orders = pd.DataFrame({
        "order_id": "ORD-" + timestamps.dt.strftime("%Y%m%d") + "-" + line_number.astype(str).str.zfill(5),
        "customer_id": customer,
        "product_id": df["StockCode"].map(product_ids),
        "quantity": quantity.astype(str),
        "unit_price": df["UnitPrice"].astype(str),
        "currency": "GBP",
        "order_timestamp": timestamps.dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "country": df["Country"].map(COUNTRY_NAMES),
        "payment_method": "unknown",
        "status": "completed",
        "day": df["day"],
    })
    orders.loc[cancelled, "status"] = "cancelled"

    # catalogue price = the usual (median) selling price of each product, in USD
    sold = df[~cancelled & (df["UnitPrice"] > 0)]
    list_prices = sold.groupby("StockCode")["UnitPrice"].median() / GBP_PER_USD
    list_prices.index = list_prices.index.map(product_ids)     # stock code -> product ID
    return orders.reset_index(drop=True), list_prices
