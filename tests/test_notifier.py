from notifier.notifier import format_alert_title


def test_format_alert_title_marks_resolved_alerts() -> None:
    alert = {
        "status": "resolved",
        "labels": {"alertname": "TaxaDeErroElevada", "severity": "warning"},
    }

    assert format_alert_title(alert) == "TaxaDeErroElevada [RESOLVIDO]"


def test_format_alert_title_keeps_firing_severity() -> None:
    alert = {
        "status": "firing",
        "labels": {"alertname": "TaxaDeErroElevada", "severity": "warning"},
    }

    assert format_alert_title(alert) == "TaxaDeErroElevada [warning]"
