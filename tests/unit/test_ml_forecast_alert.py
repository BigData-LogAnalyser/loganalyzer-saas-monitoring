"""Vérifier les alertes préventives et le blocage des prévisions anciennes."""
import pytest

from ml.forecast_alert import evaluate_forecast


def forecast(value=3):
    return [
        {"timestamp": 1800000000000 + hour * 3600000, "predicted": value}
        for hour in range(24)
    ]


def test_normal_forecast():
    rows = forecast()
    result = evaluate_forecast(rows, rows[0]["timestamp"])
    assert result["status"] == "normal"
    assert result["notification_sent"] is False


def test_high_forecast_identifies_concerned_hour():
    rows = forecast()
    rows[5]["predicted"] = 12
    result = evaluate_forecast(rows, rows[0]["timestamp"], threshold=10)
    assert result["status"] == "warning"
    assert result["hours"] == [rows[5]]
    assert result["notification_sent"] is False


def test_threshold_is_configurable():
    rows = forecast(7)
    now = rows[0]["timestamp"]
    assert evaluate_forecast(rows, now, threshold=10)["status"] == "normal"
    assert evaluate_forecast(rows, now, threshold=5)["status"] == "warning"


def test_old_forecast_is_blocked_even_with_high_values():
    rows = forecast(50)
    result = evaluate_forecast(rows, rows[0]["timestamp"] + 24 * 3600000)
    assert result["status"] == "blocked"


def test_future_start_is_blocked():
    rows = forecast(50)
    assert evaluate_forecast(
        rows, rows[0]["timestamp"] - 3600000
    )["status"] == "blocked"


def test_finished_hour_does_not_trigger_warning():
    rows = forecast()
    rows[0]["predicted"] = 50
    result = evaluate_forecast(rows, rows[1]["timestamp"])
    assert result["status"] == "normal"


@pytest.mark.parametrize("problem", ["missing", "gap", "negative", "nan"])
def test_invalid_forecast_is_rejected(problem):
    rows = forecast()
    if problem == "missing":
        rows.pop()
    elif problem == "gap":
        rows[3]["timestamp"] += 1000
    elif problem == "negative":
        rows[3]["predicted"] = -1
    else:
        rows[3]["predicted"] = float("nan")
    with pytest.raises(ValueError):
        evaluate_forecast(rows, rows[0]["timestamp"])
