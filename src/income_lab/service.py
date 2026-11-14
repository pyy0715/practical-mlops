import json

import bentoml
import mlflow.sklearn
import pandas as pd
from bentoml.exceptions import BadInput, NotFound
from pydantic import BaseModel, Field

from income_lab.config import Settings
from income_lab.data import FEATURE_COLUMNS
from income_lab.features import FEATURE_SERVICE, get_store
from income_lab.model import predict_frame


class PredictionRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128, pattern=r"^user-[0-9]{6}$")


class ModelArguments(BaseModel):
    model_tag: str


arguments = bentoml.use_arguments(ModelArguments)


@bentoml.service(workers=1, resources={"cpu": "1"}, traffic={"timeout": 30})
class IncomeClassifier:
    model_ref = bentoml.models.BentoModel(arguments.model_tag)

    def __init__(self):
        bundle = bentoml.models.get(arguments.model_tag)
        self.model_uri = bundle.info.metadata["model_uri"]
        self.model = mlflow.sklearn.load_model(self.model_ref.path_of("mlflow_model"))
        self.store = get_store(Settings.from_env())
        self.features = self.store.get_feature_service(FEATURE_SERVICE)

    @bentoml.api(input_spec=PredictionRequest)
    def predict(self, user_id: str) -> dict:
        frame = self.store.get_online_features(
            features=self.features, entity_rows=[{"user_id": user_id}]
        ).to_df()
        if frame.empty or frame[FEATURE_COLUMNS].isna().any().any():
            raise NotFound("Features not found for this user")
        frame["event_timestamp"] = pd.Timestamp.now(tz="UTC")
        try:
            prediction = predict_frame(self.model, frame, self.model_uri).iloc[0]
        except ValueError as error:
            raise BadInput(str(error)) from error
        result = {
            "user_id": user_id,
            "predicted_income": int(prediction.predicted_income),
            "income_probability": float(prediction.income_probability),
            "model_uri": self.model_uri,
        }
        print(
            json.dumps(
                {
                    "event": "income_prediction",
                    "event_timestamp": frame.event_timestamp.iloc[0].isoformat(),
                    **frame[FEATURE_COLUMNS].iloc[0].to_dict(),
                    **result,
                }
            ),
            flush=True,
        )
        return result
