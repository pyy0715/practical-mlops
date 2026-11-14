import json
import os
import socket
import subprocess
import time

import httpx
import mlflow.sklearn
import pandas as pd
import pytest

from income_lab.config import Settings
from income_lab.data import (
    FEATURE_COLUMNS,
    GROUPS,
    SNAPSHOT,
    SYNTHETIC_FEATURE_TIME,
    load_data,
)
from income_lab.features import FEATURE_SERVICE, apply, get_store
from income_lab.model import predict_frame, train
from income_lab.monitoring import (
    create_report,
    download_reference,
    read_prediction_logs,
)
from income_lab.storage import write_frame


@pytest.mark.skipif(
    os.getenv("INCOME_E2E") != "1",
    reason="Set INCOME_E2E=1 with local MLflow and Redis",
)
def test_real_model_bento_and_online_features(tmp_path, monkeypatch):
    settings = Settings(
        data_root=str(tmp_path / "data"),
        registry_uri=str(tmp_path / "registry.pb"),
        s3_endpoint="",
        redis_host="127.0.0.1:16379",
        tracking_uri="http://127.0.0.1:15000",
        work_dir=tmp_path / "work",
    )
    monkeypatch.setenv("REDIS_PASSWORD", "income-local-test")
    monkeypatch.setenv("INCOME_DATA_ROOT", settings.data_root)
    monkeypatch.setenv("FEAST_REGISTRY_URI", settings.registry_uri)
    monkeypatch.setenv("REDIS_HOST", settings.redis_host)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", settings.tracking_uri)
    monkeypatch.setenv("AWS_ENDPOINT_URL", "")
    monkeypatch.setenv("BENTOML_HOME", str(tmp_path / "bentoml"))
    raw = load_data(settings.work_dir / "income.csv").iloc[:2000].copy()
    write_frame(raw, settings.data_uri(f"{SNAPSHOT}/income.parquet"), "")
    for group, columns in GROUPS.items():
        features = raw[["user_id", *columns]].copy()
        features["event_timestamp"] = SYNTHETIC_FEATURE_TIME
        write_frame(
            features, settings.data_uri(f"{SNAPSHOT}/features/{group}.parquet"), ""
        )
    apply(settings)
    selection = train(settings)
    model_uri = selection["model_uri"]
    output = tmp_path / "bento"
    subprocess.run(
        [
            "uv",
            "run",
            "python",
            "-m",
            "income_lab.packaging",
            "--model-uri",
            model_uri,
            "--output",
            str(output),
        ],
        check=True,
    )
    manifest = json.loads((output / "manifest.json").read_text())
    reference = pd.read_parquet(
        download_reference(settings, model_uri, tmp_path / "reference")
    )
    assert (
        create_report(reference, reference, tmp_path / "report", model_uri)["drifted"]
        is False
    )
    monkeypatch.setenv("BENTOML_HOME", str(tmp_path / "fresh-store"))
    subprocess.run(["uv", "run", "bentoml", "import", manifest["archive"]], check=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log_path = tmp_path / "api.log"
    with log_path.open("w") as log:
        process = subprocess.Popen(
            [
                "uv",
                "run",
                "bentoml",
                "serve",
                manifest["bento_tag"],
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            url = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail(log_path.read_text())
                try:
                    if httpx.get(url + "/readyz").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.5)
            else:
                pytest.fail(log_path.read_text())
            user_id = raw.user_id.iloc[0]
            response = httpx.post(
                url + "/predict", json={"user_id": user_id}, timeout=30
            )
            assert response.status_code == 200, response.text
            online = (
                get_store(settings)
                .get_online_features(
                    features=get_store(settings).get_feature_service(FEATURE_SERVICE),
                    entity_rows=[{"user_id": user_id}],
                )
                .to_df()
            )
            online["event_timestamp"] = raw.event_timestamp.iloc[0]
            expected = predict_frame(
                mlflow.sklearn.load_model(model_uri), online, model_uri
            ).iloc[0]
            assert response.json()["predicted_income"] == int(expected.predicted_income)
            assert response.json()["income_probability"] == pytest.approx(
                expected.income_probability
            )
            assert response.json()["model_uri"] == model_uri
            assert (
                httpx.post(
                    url + "/predict", json={"user_id": "user-999999"}
                ).status_code
                == 404
            )
            assert httpx.post(url + "/predict", json={"user_id": ""}).status_code in (
                400,
                422,
            )
            assert httpx.get(url + "/metrics").status_code == 200
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    events = read_prediction_logs(log_path)
    assert events.user_id.tolist() == [raw.user_id.iloc[0]]
    assert set(FEATURE_COLUMNS).issubset(events.columns)
