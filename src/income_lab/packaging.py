import argparse
import json
import shutil
import subprocess
import tempfile
from contextlib import chdir
from pathlib import Path

import bentoml
import mlflow
import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient

from income_lab.config import Settings
from income_lab.data import FEATURE_COLUMNS
from income_lab.model import MODEL_NAME, validate_model_uri
from income_lab.monitoring import download_reference


def package_model(settings: Settings, model_uri: str) -> str:
    version = validate_model_uri(model_uri)
    mlflow.set_tracking_uri(settings.tracking_uri)
    model = MlflowClient().get_model_version(MODEL_NAME, version)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        downloaded = mlflow.artifacts.download_artifacts(
            artifact_uri=model_uri, dst_path=str(root / "model")
        )
        reference = download_reference(settings, model_uri, root / "reference")
        loaded = mlflow.sklearn.load_model(downloaded)
        if list(loaded.feature_names_in_) != FEATURE_COLUMNS:
            raise ValueError("Model feature columns do not match this income service")
        if list(pd.read_parquet(reference).columns) != FEATURE_COLUMNS:
            raise ValueError("Reference columns do not match this income service")
        with bentoml.models.create(
            MODEL_NAME,
            metadata={
                "model_uri": model_uri,
                "run_id": model.run_id,
                "feature_columns": FEATURE_COLUMNS,
            },
        ) as bundle:
            shutil.copytree(downloaded, bundle.path_of("mlflow_model"))
            shutil.copy2(reference, bundle.path_of("reference.parquet"))
        return str(bundle.tag)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-uri", required=True)
    parser.add_argument("--output", type=Path, default=Path(".local/income/bento"))
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    tag = package_model(Settings.from_env(), args.model_uri)
    requirements = args.output / "requirements.txt"
    subprocess.run(
        [
            "uv",
            "export",
            "--frozen",
            "--no-dev",
            "--no-emit-project",
            "--no-hashes",
            "--output-file",
            str(requirements),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    with tempfile.TemporaryDirectory() as temporary:
        context = Path(temporary)
        shutil.copytree(
            Path(__file__).parent,
            context / "income_lab",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copy2(requirements, context / "requirements.txt")
        with chdir(context):
            bento = bentoml.bentos.build(
                "income_lab.service:IncomeClassifier",
                name=MODEL_NAME,
                args={"model_tag": tag},
                include=["income_lab/**/*.py"],
                python={"requirements_txt": "requirements.txt", "lock_packages": False},
                docker={"python_version": "3.12"},
            )
    archive = bentoml.bentos.export_bento(bento.tag, str(args.output / "income.bento"))
    manifest = {
        "model_uri": args.model_uri,
        "model_tag": tag,
        "bento_tag": str(bento.tag),
        "archive": archive,
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (args.output / "bento-tag.txt").write_text(str(bento.tag) + "\n")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
