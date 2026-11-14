import pytest
import yaml
from kfp import compiler

from income_lab.pipeline import enforce_drift_policy, income_pipeline


def test_drift_gate_stops_inference():
    with pytest.raises(RuntimeError, match="Data drift"):
        enforce_drift_policy.python_func(True, True)
    enforce_drift_policy.python_func(True, False)
    enforce_drift_policy.python_func(False, True)


def test_pipeline_preserves_report_before_blocking_inference(tmp_path):
    path = tmp_path / "pipeline.yaml"
    compiler.Compiler().compile(income_pipeline, str(path))
    document = next(iter(yaml.safe_load_all(path.read_text())))
    tasks = document["root"]["dag"]["tasks"]
    assert "enforce-drift-policy" in tasks["run-inference"]["dependentTasks"]
    gate = tasks["enforce-drift-policy"]["inputs"]["parameters"]["drifted"]
    assert gate["taskOutputParameter"]["producerTask"] == "detect-drift"
    outputs = document["components"]["comp-detect-drift"]["outputDefinitions"]
    assert (
        outputs["artifacts"]["report"]["artifactType"]["schemaTitle"]
        == "system.Artifact"
    )
