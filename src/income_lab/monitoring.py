import argparse
import json
import os
from pathlib import Path

import mlflow
import pandas as pd
from evidently import DataDefinition, Dataset, Report
from evidently.metrics import DriftedColumnsCount
from evidently.presets import DataDriftPreset, DataSummaryPreset
from evidently.sdk.models import PanelMetric
from evidently.sdk.panels import DashboardPanelPlot
from evidently.ui.workspace import RemoteWorkspace
from mlflow import MlflowClient

from income_lab.config import Settings
from income_lab.data import FEATURE_COLUMNS
from income_lab.model import MODEL_NAME, validate_model_uri
from income_lab.storage import read_frame


def download_reference(settings: Settings, model_uri: str, directory: Path) -> Path:
    version = validate_model_uri(model_uri)
    mlflow.set_tracking_uri(settings.tracking_uri)
    model = MlflowClient().get_model_version(MODEL_NAME, version)
    return Path(
        mlflow.artifacts.download_artifacts(
            artifact_uri=f"runs:/{model.run_id}/monitoring/reference.parquet",
            dst_path=str(directory),
        )
    )


def create_report(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    directory: Path,
    model_uri: str,
    drift_share: float = 0.5,
    workspace_url: str = "",
) -> dict:
    validate_model_uri(model_uri)
    if not 0 < drift_share <= 1:
        raise ValueError("drift_share must be in (0, 1]")
    if reference.empty or current.empty:
        raise ValueError("Reference and current datasets must not be empty")
    definition = DataDefinition(categorical_columns=FEATURE_COLUMNS)
    metric_options = {"columns": FEATURE_COLUMNS, "method": "psi", "threshold": 0.1}
    snapshot = Report(
        [
            DriftedColumnsCount(**metric_options, drift_share=drift_share),
            DataDriftPreset(**metric_options),
            DataSummaryPreset(),
        ]
    ).run(
        current_data=Dataset.from_pandas(
            current[FEATURE_COLUMNS], data_definition=definition
        ),
        reference_data=Dataset.from_pandas(
            reference[FEATURE_COLUMNS], data_definition=definition
        ),
        metadata={"model_uri": model_uri},
    )
    drift = next(
        metric["value"]
        for metric in snapshot.dict()["metrics"]
        if metric["config"]["type"] == "evidently:metric_v2:DriftedColumnsCount"
    )
    summary = {
        "model_uri": model_uri,
        "reference_rows": len(reference),
        "current_rows": len(current),
        "columns": FEATURE_COLUMNS,
        "method": "psi",
        "column_threshold": 0.1,
        "dataset_threshold": drift_share,
        "drifted_columns": int(drift["count"]),
        "drift_share": float(drift["share"]),
        "drifted": drift["share"] >= drift_share,
    }
    if "event_timestamp" in current:
        timestamps = pd.to_datetime(current.event_timestamp, utc=True)
        summary.update(
            period_start=timestamps.min().isoformat(),
            period_end=timestamps.max().isoformat(),
        )
    directory.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(directory / "report.html"))
    snapshot.save_json(str(directory / "report.json"))
    (directory / "summary.json").write_text(json.dumps(summary, indent=2))
    if workspace_url:
        workspace = RemoteWorkspace(workspace_url)
        projects = workspace.search_project(MODEL_NAME)
        project = projects[0] if projects else workspace.create_project(MODEL_NAME)
        if not projects:
            project.dashboard.add_panel(
                DashboardPanelPlot(
                    title="Share of drifted features",
                    values=[
                        PanelMetric(
                            metric="evidently:metric_v2:DriftedColumnsCount",
                            metric_labels={"value_type": "share"},
                            legend="Drift share",
                        )
                    ],
                    plot_params={"plot_type": "line"},
                )
            )
        workspace.add_run(project.id, snapshot)
    return summary


def read_prediction_logs(path: Path) -> pd.DataFrame:
    events = []
    for line in path.read_text().splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("event") == "income_prediction":
            events.append(event)
    return pd.DataFrame(events)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-uri", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--current")
    source.add_argument("--prediction-logs", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--drift-share", type=float, default=0.5)
    parser.add_argument(
        "--workspace-url", default=os.getenv("EVIDENTLY_WORKSPACE_URL", "")
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    reference = pd.read_parquet(
        download_reference(settings, args.model_uri, args.output / "reference")
    )
    current = (
        read_prediction_logs(args.prediction_logs)
        if args.prediction_logs
        else read_frame(args.current, settings.s3_endpoint)
    )
    if args.prediction_logs:
        current = (
            current[current.model_uri == args.model_uri]
            if not current.empty
            else current
        )
    print(
        json.dumps(
            create_report(
                reference,
                current,
                args.output,
                args.model_uri,
                args.drift_share,
                args.workspace_url,
            )
        )
    )


if __name__ == "__main__":
    main()
