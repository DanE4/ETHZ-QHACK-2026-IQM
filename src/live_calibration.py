from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from src.calibration import edge_key, load_calibration_snapshot, normalize_qubit_name, qubit_sort_key
from src.project_types import CalibrationSnapshot, EdgeCalibration, QubitCalibration


logger = logging.getLogger(__name__)

QUBIT_RE = re.compile(r"QB\d+", re.IGNORECASE)


def _backend_calibration_set_id(backend: Any) -> str | None:
    for attr in ("calibration_set_id", "_calibration_set_id"):
        value = getattr(backend, attr, None)
        if value is not None:
            return str(value)
    client = getattr(backend, "client", None)
    value = getattr(client, "calibration_set_id", None)
    return str(value) if value is not None else None


def _server_default_calibration_set_id(backend: Any) -> str | None:
    client = getattr(backend, "client", None)
    if client is None:
        return None
    candidate = getattr(client, "get_default_calibration_set_id", None)
    if callable(candidate):
        try:
            value = candidate()
            if value is not None:
                return str(value)
        except Exception:
            return None
    value = getattr(client, "default_calibration_set_id", None)
    return str(value) if value is not None else None


@dataclass(slots=True)
class _IQMCDMIntegration:
    available: bool
    reason: str | None = None
    CalibrationDataManager: Any = None


def _load_cdm() -> _IQMCDMIntegration:
    try:
        from iqm.qubit_selector.qubit_selector import CalibrationDataManager  # type: ignore[import-untyped]
    except ModuleNotFoundError as exc:
        return _IQMCDMIntegration(available=False, reason=f"iqm-qubit-selector not installed: {exc.name}")
    return _IQMCDMIntegration(available=True, CalibrationDataManager=CalibrationDataManager)


def _as_plain_payload(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): _as_plain_payload(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_as_plain_payload(item) for item in value]
    if hasattr(value, "to_dict"):
        return _as_plain_payload(value.to_dict())
    if hasattr(value, "__dict__"):
        return {
            str(key): _as_plain_payload(item)
            for key, item in vars(value).items()
            if not str(key).startswith("_")
        }
    return str(value)


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _metric_name(path: list[str]) -> str:
    return ".".join(path).lower()


def _iter_metric_records(payload: Any, path: list[str] | None = None) -> list[tuple[list[str], Any]]:
    path = list(path or [])
    if isinstance(payload, dict):
        records: list[tuple[list[str], Any]] = []
        for key, value in payload.items():
            records.extend(_iter_metric_records(value, [*path, str(key)]))
        return records
    if isinstance(payload, list):
        records = []
        for index, value in enumerate(payload):
            if isinstance(value, dict) and any(key in value for key in ("dut_field", "name", "metric", "component")):
                label = str(value.get("dut_field") or value.get("name") or value.get("metric") or value.get("component"))
                records.append(([*path, label], value.get("value", value.get("fidelity"))))
            else:
                records.extend(_iter_metric_records(value, [*path, str(index)]))
        return records
    return [(path, payload)]


def _apply_qubit_metric(qubit: QubitCalibration, metric: str, value: float) -> None:
    qubit.metrics[metric] = value
    if "readout" in metric or "ssro" in metric:
        qubit.readout_fidelity = value
    elif "qnd" in metric or "repeatability" in metric:
        qubit.qndness = value if qubit.qndness is None else min(qubit.qndness, value)
    elif "t1" in metric:
        qubit.t1_time = value
    elif "t2_echo" in metric:
        qubit.t2_echo_time = value
    elif "t2" in metric:
        qubit.t2_time = value
    elif "1q" in metric or "single" in metric or "xy" in metric:
        qubit.one_qubit_fidelity = value


def _apply_edge_metric(edge: EdgeCalibration, metric: str, value: float) -> None:
    edge.metrics[metric] = value
    if "irb" in metric and ("cz" in metric or "gate" in metric or "fidelity" in metric):
        edge.irb_fidelity = value
        edge.cz_fidelity = value
    elif "rb" in metric and ("cz" in metric or "gate" in metric or "fidelity" in metric):
        edge.rb_fidelity = value
        if edge.cz_fidelity is None:
            edge.cz_fidelity = value
    elif "cz" in metric or "gate" in metric or "fidelity" in metric:
        edge.cz_fidelity = value


def _normalize_cdm_calibration(
    calibration_data: Any,
    source_name: str = "iqm_cdm",
    created_timestamp: str | None = None,
) -> CalibrationSnapshot:
    plain_payload = _as_plain_payload(calibration_data)
    raw = json.dumps(plain_payload, sort_keys=True, default=str).encode("utf-8")
    qubits: dict[str, QubitCalibration] = {}
    edges: dict[str, EdgeCalibration] = {}

    for path, raw_value in _iter_metric_records(plain_payload):
        value = _float_or_none(raw_value)
        if value is None:
            continue
        joined_path = ".".join(path)
        qubit_names = [normalize_qubit_name(match.group(0)) for match in QUBIT_RE.finditer(joined_path)]
        unique_qubits = list(dict.fromkeys(qubit_names))
        metric = _metric_name(path)
        if len(unique_qubits) >= 2:
            key = edge_key(unique_qubits[0], unique_qubits[1])
            if key not in edges:
                left, right = key.split("__")
                edges[key] = EdgeCalibration(name=key, physical_qubits=(left, right))
            _apply_edge_metric(edges[key], metric, value)
        elif len(unique_qubits) == 1:
            qubit = qubits.setdefault(unique_qubits[0], QubitCalibration(name=unique_qubits[0]))
            _apply_qubit_metric(qubit, metric, value)

    return CalibrationSnapshot(
        source_path=source_name,
        sha256=hashlib.sha256(raw).hexdigest(),
        created_timestamp=created_timestamp,
        dut_label=None,
        observation_count=len(_iter_metric_records(plain_payload)),
        invalid_observation_count=0,
        qubits=dict(sorted(qubits.items(), key=lambda item: qubit_sort_key(item[0]))),
        edges=dict(sorted(edges.items(), key=lambda item: [qubit_sort_key(part) for part in item[0].split("__")])),
        metadata={"source_type": "iqm_cdm", "raw_shape": plain_payload.__class__.__name__},
    )


def _fetch_cdm_calibration(backend: Any) -> CalibrationSnapshot | None:
    """Fetch calibration via iqm-qubit-selector CalibrationDataManager (optional)."""
    cdm_integration = _load_cdm()
    if not cdm_integration.available:
        logger.warning("[calibration] iqm-qubit-selector not available — %s", cdm_integration.reason)
        return None

    try:
        cdm = cdm_integration.CalibrationDataManager()
        raw = cdm.get_calibration_fidelities(backend)
        if raw is None:
            logger.warning("[calibration] CalibrationDataManager returned no data")
            return None

        # Flatten {metric: {qubit_or_edge_id: value}} → {qubit/edge_name: {metric: value}}
        normalized_data: dict[str, dict[str, Any]] = {}
        for metric_name, qubit_or_edge_dict in raw.items():
            if not isinstance(qubit_or_edge_dict, dict):
                continue
            for qubit_or_edge_id, value in qubit_or_edge_dict.items():
                if isinstance(qubit_or_edge_id, tuple) and len(qubit_or_edge_id) == 2:
                    q0 = normalize_qubit_name(f"QB{qubit_or_edge_id[0]}")
                    q1 = normalize_qubit_name(f"QB{qubit_or_edge_id[1]}")
                    key = edge_key(q0, q1)
                    normalized_data.setdefault(key, {})[metric_name] = value
                else:
                    name = normalize_qubit_name(f"QB{qubit_or_edge_id}")
                    normalized_data.setdefault(name, {})[metric_name] = value

        return _normalize_cdm_calibration(normalized_data)
    except Exception as exc:
        logger.warning("[calibration] CalibrationDataManager failed: %s", exc)
        return None


def _fetch_target_calibration(backend: Any) -> CalibrationSnapshot | None:
    """Extract calibration from backend.target (Qiskit BackendV2, always available).

    Provides readout error per qubit and CZ gate error per edge.
    T1/T2 are not exposed by BackendV2.target and will be absent.
    """
    target = getattr(backend, "target", None)
    if target is None:
        return None

    qubit_names: list[str] = []
    for attr in ("qubit_names", "physical_qubits"):
        value = getattr(backend, attr, None)
        if value:
            qubit_names = [str(q) for q in value]
            break
    if not qubit_names:
        num_qubits = int(getattr(backend, "num_qubits", 0) or 0)
        qubit_names = [f"QB{i + 1}" for i in range(num_qubits)]

    qubits: dict[str, QubitCalibration] = {}
    edges: dict[str, EdgeCalibration] = {}

    try:
        measure_props: dict = target.operation_properties("measure") or {}  # type: ignore[assignment]
        for qargs, props in measure_props.items():  # type: ignore[union-attr]
            if props is None or not qargs:
                continue
            idx: int = qargs[0]
            if idx >= len(qubit_names):
                continue
            name = normalize_qubit_name(qubit_names[idx])
            error = getattr(props, "error", None)
            if error is not None:
                q = qubits.setdefault(name, QubitCalibration(name=name))
                q.readout_fidelity = max(0.0, 1.0 - float(error))
    except Exception:
        pass

    try:
        gate_props: dict = target.operation_properties("cz") or {}  # type: ignore[assignment]
    except Exception:
        gate_props = {}
    for qargs, props in gate_props.items():  # type: ignore[union-attr]
        if props is None or len(qargs) < 2:
            continue
        idx_a, idx_b = qargs[0], qargs[1]
        if idx_a >= len(qubit_names) or idx_b >= len(qubit_names):
            continue
        name_a = normalize_qubit_name(qubit_names[idx_a])
        name_b = normalize_qubit_name(qubit_names[idx_b])
        key = edge_key(name_a, name_b)
        error = getattr(props, "error", None)
        if error is not None:
            if key not in edges:
                left, right = key.split("__")
                edges[key] = EdgeCalibration(name=key, physical_qubits=(left, right))
            edges[key].cz_fidelity = max(0.0, 1.0 - float(error))

    if not qubits and not edges:
        return None

    raw = json.dumps({"source": "backend.target"}).encode()
    return CalibrationSnapshot(
        source_path="backend.target",
        sha256=hashlib.sha256(raw).hexdigest(),
        created_timestamp=None,
        dut_label=None,
        observation_count=len(qubits) + len(edges),
        invalid_observation_count=0,
        qubits=dict(sorted(qubits.items(), key=lambda item: qubit_sort_key(item[0]))),
        edges=dict(sorted(edges.items(), key=lambda item: [qubit_sort_key(p) for p in item[0].split("__")])),
        metadata={
            "source_type": "qiskit_backend_target",
            "backend_calibration_set_id": _backend_calibration_set_id(backend),
            "server_default_calibration_set_id": _server_default_calibration_set_id(backend),
        },
    )


def fetch_live_calibration(
    backend: Any,
    calibration_source: str = "iqm",
) -> CalibrationSnapshot | None:
    """Fetch a calibration snapshot from a live IQM backend.

    calibration_source="iqm"            — try CalibrationDataManager first (requires
                                           iqm-qubit-selector), then fall back to backend.target.
    calibration_source="backend_target" — read from backend.target only (always available).
    """
    if calibration_source == "iqm":
        snapshot = _fetch_cdm_calibration(backend)
        if snapshot is not None:
            print(f"[calibration] loaded via CalibrationDataManager  "
                  f"qubits={len(snapshot.qubits)}  edges={len(snapshot.edges)}")
            return snapshot
        print("[calibration] CalibrationDataManager unavailable — falling back to backend.target")

    snapshot = _fetch_target_calibration(backend)
    if snapshot is not None:
        print(f"[calibration] loaded via backend.target  "
              f"qubits={len(snapshot.qubits)}  edges={len(snapshot.edges)}")
    else:
        print("[calibration] backend.target yielded no calibration data")
    return snapshot


def fetch_live_calibration_with_fallback(
    backend: Any,
    fallback_calibration_path: str | None = None,
    calibration_source: str = "iqm",
) -> CalibrationSnapshot | None:
    """Fetch live calibration, falling back to a local JSON snapshot if unavailable."""
    backend_cal_set = _backend_calibration_set_id(backend)
    server_default_cal_set = _server_default_calibration_set_id(backend)
    if backend_cal_set and server_default_cal_set and backend_cal_set != server_default_cal_set:
        logger.warning(
            "[calibration] backend calibration_set_id (%s) differs from server default (%s) — "
            "recreate the backend to pick up the latest calibration set.",
            backend_cal_set,
            server_default_cal_set,
        )

    snapshot = fetch_live_calibration(backend, calibration_source=calibration_source)
    if snapshot is not None:
        snapshot.metadata = {
            **dict(snapshot.metadata),
            "backend_calibration_set_id": backend_cal_set,
            "server_default_calibration_set_id": server_default_cal_set,
        }
        return snapshot

    if fallback_calibration_path:
        print(f"[calibration] falling back to local file: {fallback_calibration_path}")
        try:
            local_snapshot = load_calibration_snapshot(fallback_calibration_path)
            local_snapshot.metadata = {
                **dict(local_snapshot.metadata),
                "source_type": "local_snapshot_fallback",
                "backend_calibration_set_id": backend_cal_set,
                "server_default_calibration_set_id": server_default_cal_set,
            }
            return local_snapshot
        except Exception as exc:
            logger.warning("[calibration] local fallback failed: %s", exc)
    return None
