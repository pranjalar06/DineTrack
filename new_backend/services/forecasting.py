import os

import pandas as pd
import numpy as np

from statsmodels.tsa.arima.model import ARIMA

# SIZE MULTIPLIERS
# The ingredient dataset represents the base/half serving.
# We convert all historical sales into equivalent base servings.

SIZE_MULTIPLIER = {
    "Half": 1.0,
    "Medium": 1.35,
    "Large": 1.75
}


# ---------------------------------------------------------
# LOAD SALES
# ---------------------------------------------------------

def load_sales(path="data/two_month_sales_data.csv"):

    df = pd.read_csv(path)

    df["Date"] = pd.to_datetime(df["Date"])

    df["Scale"] = (
        df["Size"]
        .map(SIZE_MULTIPLIER)
        .fillna(1.0)
    )

    # Convert different sizes to equivalent base servings
    df["Equivalent_Sales"] = (
        df["Quantity_Sold"] * df["Scale"]
    )

    return df


# ---------------------------------------------------------
# TRIM SPARSE TRAILING DAYS
# ---------------------------------------------------------
#
# Live POS sales get appended to the sales file with today's date,
# which can land days after the last full trading day in the bulk
# historical data. A handful of POS test rows then read as a near-
# empty trailing day, and prepare_daily_series() zero-fills the gap
# in between — which corrupts both the forecast and the accuracy
# backtest if that gap falls inside their lookback window. Trim any
# trailing days that don't look like a real, fully-logged trading day
# before feeding data into forecasting/backtesting.

def trim_sparse_trailing_days(df, min_rows_per_day=20):

    if df.empty:
        return df

    daily_counts = df.groupby("Date").size()

    good_dates = daily_counts[
        daily_counts >= min_rows_per_day
    ].index

    if len(good_dates) == 0:
        return df

    cutoff = good_dates.max()

    return df[df["Date"] <= cutoff].copy()


# PREPARE DAILY SERIES

def prepare_daily_series(sales, item):

    item_data = sales[
        sales["Item"] == item
    ]

    daily = (
        item_data
        .groupby("Date")["Equivalent_Sales"]
        .sum()
    )

    # Create complete daily index
    # Missing sales = zero sales
    full_index = pd.date_range(
        sales["Date"].min(),
        sales["Date"].max(),
        freq="D"
    )

    daily = (
        daily
        .reindex(full_index, fill_value=0)
    )

    daily.index.name = "Date"

    return daily


# ---------------------------------------------------------
# FESTIVAL CALENDAR
# ---------------------------------------------------------
#
# Known festival / holiday dates. Like any calendar they are known
# in advance, so the model may use them for future days.

FESTIVAL_CALENDAR_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "festival_calendar.csv"
)


def load_festival_calendar(path=FESTIVAL_CALENDAR_FILE):

    if not os.path.exists(path):
        return {}

    cal = pd.read_csv(path)

    return {
        pd.Timestamp(row["Date"]): str(row["Festival"])
        for _, row in cal.iterrows()
    }


# ---------------------------------------------------------
# CALENDAR EFFECTS
# ---------------------------------------------------------
#
# Plain ARIMA flattens out within a few days, so it misses both the
# weekly rhythm and festival spikes. CalendarEffects learns, from
# past sales only:
#
#   - a day-of-week factor (e.g. Saturday = 1.2x an average day)
#   - a festival uplift: how much busier past festival days were than
#     the same weekday in the weeks before them
#
# Sales are divided by these factors before ARIMA is fitted and the
# forecast is multiplied back, so festival days and weekends in the
# forecast window rise the way they did historically.

class CalendarEffects:

    LOOKBACK_DAYS = 56
    BASELINE_WEEKS = 4

    def __init__(self, sales, festivals=None):

        self.festivals = (
            load_festival_calendar() if festivals is None else festivals
        )

        self.dow = np.ones(7)
        self.uplift = 1.0
        self.learned_from = []

        if sales.empty:
            return

        total = sales.groupby("Date")["Equivalent_Sales"].sum()
        total = total.reindex(
            pd.date_range(total.index.min(), total.index.max(), freq="D"),
            fill_value=0
        )

        is_festival = total.index.isin(list(self.festivals))

        # Day-of-week factors from recent ordinary days
        recent = total[~is_festival].tail(self.LOOKBACK_DAYS)
        recent = recent[recent > 0]

        if len(recent) >= 14 and recent.mean() > 0:

            by_dow = recent.groupby(recent.index.dayofweek).mean()
            self.dow = np.array([
                by_dow.get(d, recent.mean()) / recent.mean()
                for d in range(7)
            ])

        # Festival uplift vs. the same weekday in the weeks before
        ratios = []

        for day, name in sorted(self.festivals.items()):

            if day not in total.index or total[day] <= 0:
                continue

            baseline_days = [
                day - pd.Timedelta(weeks=w)
                for w in range(1, self.BASELINE_WEEKS + 1)
            ]
            baseline = [
                total[d] for d in baseline_days
                if d in total.index and d not in self.festivals and total[d] > 0
            ]

            if len(baseline) >= 2:
                ratios.append(total[day] / np.mean(baseline))
                self.learned_from.append(name)

        if ratios:
            self.uplift = float(np.clip(np.mean(ratios), 1.0, 2.5))

    def factors(self, dates):

        dates = pd.DatetimeIndex(dates)

        return np.array([
            self.dow[d.dayofweek] * (self.uplift if d in self.festivals else 1.0)
            for d in dates
        ])

    def festival_on(self, date):

        return self.festivals.get(pd.Timestamp(date))


# ---------------------------------------------------------
# ARIMA FORECAST
# ---------------------------------------------------------

def _plain_arima(series, days):

    # Very small datasets can cause ARIMA instability.
    # Fallback to moving average in that situation.

    if len(series) < 15:

        avg = series.tail(7).mean()

        return np.repeat(max(avg, 0), days)

    try:

        model = ARIMA(
            series,
            order=(2, 1, 2)
        )

        model_fit = model.fit()

        forecast = model_fit.forecast(
            steps=days
        )

        forecast = np.maximum(
            forecast,
            0
        )

        return np.asarray(forecast)

    except Exception:

        # Safe fallback
        avg = series.tail(7).mean()

        return np.repeat(
            max(avg, 0),
            days
        )


def arima_forecast(series, days=7, effects=None):

    if effects is None or len(series) == 0:
        return _plain_arima(series, days)

    future = pd.date_range(
        series.index[-1] + pd.Timedelta(days=1),
        periods=days,
        freq="D"
    )

    adjusted = series / effects.factors(series.index)

    return _plain_arima(adjusted, days) * effects.factors(future)


# ---------------------------------------------------------
# FORECAST ALL ITEMS
# ---------------------------------------------------------

def forecast_all_items(
    sales,
    days=7
):

    items = sales["Item"].unique()

    results = []

    last_date = sales["Date"].max()

    future_dates = pd.date_range(
        last_date + pd.Timedelta(days=1),
        periods=days,
        freq="D"
    )

    effects = CalendarEffects(sales)

    for item in items:

        series = prepare_daily_series(
            sales,
            item
        )

        forecast = arima_forecast(
            series,
            days,
            effects
        )

        for date, value in zip(
            future_dates,
            forecast
        ):

            results.append({

                "date":
                    date.strftime("%Y-%m-%d"),

                "item":
                    item,

                "forecast_quantity":
                    round(float(value), 2)

            })

    return pd.DataFrame(results)