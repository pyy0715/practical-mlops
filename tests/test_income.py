import json

import pandas as pd
import pytest

from income_lab.data import FEATURE_COLUMNS
from income_lab.model import make_model, predict_frame, validate_model_uri
from income_lab.monitoring import create_report, read_prediction_logs


@pytest.fixture
def features():
    return pd.DataFrame(
        {
            "user_id": [f"user-{i:06d}" for i in range(200)],
            "event_timestamp": pd.Timestamp("2023-01-02T00:00:00Z"),
            **{column: ["a", "b"] * 100 for column in FEATURE_COLUMNS},
        }
    )


def test_prediction_reuses_training_preprocessing(features):
    model = make_model("tree", 42)
    model.fit(features[FEATURE_COLUMNS], [0, 1] * 100)
    result = predict_frame(model, features, "models:/income-classifier/3")
    assert result.predicted_income.tolist() == [0, 1] * 100
    assert result.income_probability.tolist() == [0.0, 1.0] * 100
    assert result.model_uri.unique().tolist() == ["models:/income-classifier/3"]
    with pytest.raises(ValueError, match="missing"):
        predict_frame(model, features.assign(Education=None), result.model_uri[0])


@pytest.mark.parametrize(
    "uri",
    [
        "models:/income-classifier@candidate",
        "models:/income-classifier/latest",
        "models:/other/1",
    ],
)
def test_mutable_or_unrelated_models_are_rejected(uri):
    with pytest.raises(ValueError, match="immutable"):
        validate_model_uri(uri)


def test_drift_report_distinguishes_unchanged_and_shifted_data(features, tmp_path):
    unchanged = create_report(
        features, features, tmp_path / "unchanged", "models:/income-classifier/3"
    )
    shifted = features.assign(**{column: "new-category" for column in FEATURE_COLUMNS})
    changed = create_report(
        features, shifted, tmp_path / "changed", "models:/income-classifier/3"
    )
    assert unchanged["drifted"] is False
    assert changed["drifted"] is True
    assert changed["drift_share"] == 1.0
    saved = json.loads((tmp_path / "changed" / "summary.json").read_text())
    assert saved["model_uri"] == "models:/income-classifier/3"
    assert saved["current_rows"] == len(features)
    assert (tmp_path / "changed" / "report.html").is_file()
    assert (tmp_path / "changed" / "report.json").is_file()


def test_monitor_reads_only_prediction_events(tmp_path):
    path = tmp_path / "predictions.log"
    path.write_text(
        'startup message\n{"event": "other"}\n'
        + json.dumps(
            {"event": "income_prediction", "user_id": "user-000001", "Education": "a"}
        )
        + "\n"
    )
    assert read_prediction_logs(path).user_id.tolist() == ["user-000001"]
