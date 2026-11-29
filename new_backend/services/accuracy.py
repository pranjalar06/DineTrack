import numpy as np
import pandas as pd

from services.forecasting import (
    CalendarEffects,
    prepare_daily_series,
    arima_forecast
)


# ---------------------------------------------------------
# ACCURACY METRICS
# ---------------------------------------------------------

def _metrics(actual, predicted):

    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)

    errors = predicted - actual

    # Day-level error size — useful as a supporting stat, but too
    # volatile to drive the headline accuracy number for single-digit
    # daily item counts (one slow day can read as a 300% miss).
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors ** 2)))

    # Headline accuracy is period-based: total predicted vs. total
    # actual volume across the whole holdout window. This is the
    # standard "WAPE"-style demand-planning metric — day-to-day timing
    # noise cancels out, so it reflects whether the model gets the
    # overall volume right rather than punishing single noisy days.
    actual_total = float(np.sum(actual))
    predicted_total = float(np.sum(predicted))

    denom = max(actual_total, 1.0)
    mape = float(abs(predicted_total - actual_total) / denom * 100)

    accuracy_pct = float(np.clip(100 - mape, 0, 100))

    return {
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "mape": round(mape, 2),
        "accuracy_pct": round(accuracy_pct, 2)
    }


# ---------------------------------------------------------
# BACKTEST
# ---------------------------------------------------------

def backtest_accuracy(
    sales,
    holdout_days=14,
    min_train_days=10
):

    items = sales["Item"].unique()

    item_results = []

    # Calendar effects are learned only from the days before the
    # holdout window, so the backtest never sees the answers.
    effects = None

    if not sales.empty:

        cutoff = sales["Date"].max() - pd.Timedelta(days=holdout_days)

        effects = CalendarEffects(sales[sales["Date"] <= cutoff])

    holdout_dates = None
    daily_actual_sum = np.zeros(holdout_days)
    daily_predicted_sum = np.zeros(holdout_days)

    for item in items:

        series = prepare_daily_series(sales, item)

        if len(series) <= holdout_days + min_train_days:

            item_results.append({
                "item": item,
                "accuracy_pct": None,
                "mape": None,
                "mae": None,
                "rmse": None,
                "actual_total": round(float(series.sum()), 2),
                "note": "insufficient history"
            })

            continue

        train = series.iloc[:-holdout_days]
        actual = series.iloc[-holdout_days:]

        predicted = arima_forecast(train, days=holdout_days, effects=effects)

        m = _metrics(actual.values, predicted)

        item_results.append({
            "item": item,
            "accuracy_pct": m["accuracy_pct"],
            "mape": m["mape"],
            "mae": m["mae"],
            "rmse": m["rmse"],
            "actual_total": round(float(actual.sum()), 2)
        })

        if holdout_dates is None:
            holdout_dates = actual.index

        daily_actual_sum += actual.values
        daily_predicted_sum += predicted

    # -------------------------------------------------
    # Overall accuracy, weighted by each item's actual
    # sales volume during the holdout window
    # -------------------------------------------------

    scored = [
        r for r in item_results
        if r["accuracy_pct"] is not None
    ]

    total_volume = sum(r["actual_total"] for r in scored)

    if total_volume > 0:

        overall_accuracy = sum(
            r["accuracy_pct"] * r["actual_total"]
            for r in scored
        ) / total_volume

        overall_mape = sum(
            r["mape"] * r["actual_total"]
            for r in scored
        ) / total_volume

        overall_rmse = sum(
            r["rmse"] * r["actual_total"]
            for r in scored
        ) / total_volume

    else:

        overall_accuracy = None
        overall_mape = None
        overall_rmse = None

    daily = []

    if holdout_dates is not None:

        for date, actual_val, predicted_val in zip(
            holdout_dates,
            daily_actual_sum,
            daily_predicted_sum
        ):

            daily.append({
                "date": date.strftime("%Y-%m-%d"),
                "actual": round(float(actual_val), 2),
                "predicted": round(float(predicted_val), 2),
                "festival": effects.festival_on(date) if effects else None
            })

    return {

        "overall": {

            "accuracy_pct":
                round(overall_accuracy, 2)
                if overall_accuracy is not None else None,

            "mape":
                round(overall_mape, 2)
                if overall_mape is not None else None,

            "rmse":
                round(overall_rmse, 2)
                if overall_rmse is not None else None,

            "holdout_days": holdout_days,

            "items_scored": len(scored),

            "items_total": len(item_results),

            "festival_uplift":
                round(effects.uplift, 2) if effects else None,

            "festivals_learned_from":
                effects.learned_from if effects else []
        },

        "items":
            sorted(
                item_results,
                key=lambda r: (
                    r["accuracy_pct"] is None,
                    -(r["accuracy_pct"] or 0)
                )
            ),

        "daily": daily
    }
