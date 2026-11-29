"""Loads trained model artifacts once and caches them for the API and worker."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from app.core.config import get_settings
from app.ml.anomaly_detection.isolation_forest import IsolationForestDetector
from app.ml.root_cause.model import RootCauseModel

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_detector: IsolationForestDetector | None = None
_rca: RootCauseModel | None = None
_loaded = False


def _load() -> None:
    global _detector, _rca, _loaded
    art: Path = get_settings().artifacts_dir
    try:
        _detector = IsolationForestDetector.load(art / "isolation_forest.joblib")
    except FileNotFoundError:
        logger.warning("Isolation Forest artifact missing; only statistical detection is available. "
                       "Run `python ml/train_anomaly_model.py`.")
        _detector = None
    try:
        _rca = RootCauseModel.load(art)
    except Exception:  # xgboost raises XGBoostError for a missing file
        logger.warning("Root-cause model artifact missing; using the heuristic fallback. "
                       "Run `python ml/train_root_cause_model.py`.")
        _rca = None
    _loaded = True


def get_detector() -> IsolationForestDetector | None:
    with _lock:
        if not _loaded:
            _load()
        return _detector


def get_rca_model() -> RootCauseModel | None:
    with _lock:
        if not _loaded:
            _load()
        return _rca


def reload_models() -> None:
    global _loaded
    with _lock:
        _loaded = False
        _load()


def status() -> dict:
    det, rca = get_detector(), get_rca_model()
    return {
        "isolation_forest": {"loaded": det is not None, "threshold": det.threshold if det else None,
                             "trained_at": det.trained_at if det else None,
                             "training_rows": det.training_rows if det else None},
        "root_cause": {"loaded": rca is not None, **({k: rca.metadata.get(k) for k in
                       ("model_name", "trained_at", "training_incidents", "detection_method")} if rca else {})},
    }
