from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from src.project_types import CalibrationSnapshot, EdgeCalibration, QubitCalibration

QUBIT_RE = re.compile(r"QB\d+", re.IGNORECASE)


def resolve_calibration_path(path: str | Path) -> Path:
    return Path(path)


def qubit_sort_key(name: str) -> tuple[int, str]:
    match = re.fullmatch(r"QB(\d+)", name.upper())
    if not match:
        return (10**9, name)
    return (int(match.group(1)), name.upper())


def normalize_qubit_name(name: str) -> str:
    match = re.fullmatch(r"QB(\d+)", name.strip(), re.IGNORECASE)
    if not match:
        raise ValueError(f"Unsupported qubit label: {name}")
    return f"QB{int(match.group(1))}"


def edge_key(left: str, right: str) -> str:
    first, second = sorted((normalize_qubit_name(left), normalize_qubit_name(right)), key=qubit_sort_key)
    return f"{first}__{second}"


def _metric_leaf(dut_field: str) -> str:
    leaf = dut_field.rsplit(".", maxsplit=1)[-1]
    return leaf.split(":", maxsplit=1)[0].lower()


def _metric_prefix(dut_field: str) -> str:
    field = dut_field.lower()
    field = re.sub(r"qb\d+__qb\d+", "edge", field)
    field = re.sub(r"qb\d+", "qubit", field)
    field = field.replace("metrics.", "")
    return re.sub(r"[^a-z0-9]+", "_", field).strip("_")


def _float_value(observation: dict[str, Any], key: str = "value") -> float | None:
    value = observation.get(key)
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _store_metric(metrics: dict[str, float], key: str, value: float, uncertainty: float | None) -> None:
    metrics[key] = value
    if uncertainty is not None:
        metrics[f"{key}_uncertainty"] = uncertainty


def _qubit(qubits: dict[str, QubitCalibration], name: str) -> QubitCalibration:
    normalized = normalize_qubit_name(name)
    if normalized not in qubits:
        qubits[normalized] = QubitCalibration(name=normalized)
    return qubits[normalized]


def _edge(edges: dict[str, EdgeCalibration], left: str, right: str) -> EdgeCalibration:
    key = edge_key(left, right)
    if key not in edges:
        first, second = key.split("__")
        edges[key] = EdgeCalibration(name=key, physical_qubits=(first, second))
    return edges[key]


def _apply_qubit_metric(qubit: QubitCalibration, dut_field: str, value: float, invalid: bool, uncertainty: float | None) -> None:
    field = dut_field.lower()
    leaf = _metric_leaf(dut_field)
    prefix = _metric_prefix(dut_field)

    # Keep both a backwards-compatible leaf key and a full key to avoid collisions
    # between multiple `.fidelity` observations.
    _store_metric(qubit.metrics, leaf, value, uncertainty)
    _store_metric(qubit.metrics, prefix, value, uncertainty)

    qubit.invalid = qubit.invalid or invalid
    if invalid:
        return

    if leaf == "error_0_to_1":
        qubit.error_0_to_1 = value
        _store_metric(qubit.metrics, "readout_error_0_to_1", value, uncertainty)
    elif leaf == "error_1_to_0":
        qubit.error_1_to_0 = value
        _store_metric(qubit.metrics, "readout_error_1_to_0", value, uncertainty)
    elif leaf == "repeatability":
        qubit.repeatability = value
        _store_metric(qubit.metrics, "repeatability", value, uncertainty)
    elif leaf in {"qndness_0", "qndness_1"}:
        _store_metric(qubit.metrics, leaf, value, uncertainty)
        qnd_values = [qubit.metrics[key] for key in ("qndness_0", "qndness_1") if key in qubit.metrics]
        if qnd_values:
            qubit.qndness = min(qnd_values)
            # Conservative QNDness: both states must be QND-like.
            _store_metric(qubit.metrics, "qndness", qubit.qndness, uncertainty)
    elif leaf == "fidelity" and "metrics.ssro." in field:
        qubit.readout_fidelity = value
        _store_metric(qubit.metrics, "readout_fidelity", value, uncertainty)
    elif leaf == "fidelity" and "metrics.qndness." in field and qubit.qndness is None:
        qubit.qndness = value
        _store_metric(qubit.metrics, "qndness", value, uncertainty)
    elif leaf == "fidelity" and "xy_sx" in field:
        qubit.one_qubit_fidelity = value
        _store_metric(qubit.metrics, "one_qubit_fidelity", value, uncertainty)
    elif leaf == "t1_time":
        qubit.t1_time = value
        _store_metric(qubit.metrics, "t1_time", value, uncertainty)
    elif leaf == "t2_time":
        qubit.t2_time = value
        _store_metric(qubit.metrics, "t2_time", value, uncertainty)
    elif "t2_echo" in leaf:
        qubit.t2_echo_time = value
        _store_metric(qubit.metrics, "t2_echo_time", value, uncertainty)


def _apply_edge_metric(edge: EdgeCalibration, dut_field: str, value: float, invalid: bool, uncertainty: float | None) -> None:
    field = dut_field.lower()
    prefix = _metric_prefix(dut_field)
    leaf = _metric_leaf(dut_field)
    _store_metric(edge.metrics, leaf, value, uncertainty)
    _store_metric(edge.metrics, prefix, value, uncertainty)

    edge.invalid = edge.invalid or invalid
    if invalid or "fidelity" not in field:
        return
    if ".irb." in field and ".cz." in field:
        edge.irb_fidelity = value
        edge.cz_fidelity = value
        _store_metric(edge.metrics, "irb_fidelity", value, uncertainty)
        _store_metric(edge.metrics, "cz_fidelity", value, uncertainty)
    elif ".rb." in field and "cz" in field:
        edge.rb_fidelity = value
        _store_metric(edge.metrics, "rb_fidelity", value, uncertainty)
        if edge.cz_fidelity is None:
            edge.cz_fidelity = value
            _store_metric(edge.metrics, "cz_fidelity", value, uncertainty)
    elif "cz" in field and edge.cz_fidelity is None:
        edge.cz_fidelity = value
        _store_metric(edge.metrics, "cz_fidelity", value, uncertainty)


def load_calibration_snapshot(path: str | Path) -> CalibrationSnapshot:
    source = resolve_calibration_path(path)
    print(f"[calibration] loading snapshot from {source.name}")
    raw = source.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    observations = list(payload.get("observations", []))
    qubits: dict[str, QubitCalibration] = {}
    edges: dict[str, EdgeCalibration] = {}
    invalid_count = 0

    for observation in observations:
        dut_field = str(observation.get("dut_field", ""))
        value = _float_value(observation, "value")
        if value is None:
            continue
        uncertainty = _float_value(observation, "uncertainty")
        invalid = bool(observation.get("invalid", False))
        invalid_count += int(invalid)
        qubit_names = [normalize_qubit_name(match.group(0)) for match in QUBIT_RE.finditer(dut_field)]
        unique_qubits = list(dict.fromkeys(qubit_names))
        if "__" in dut_field and len(unique_qubits) == 2:
            _apply_edge_metric(_edge(edges, unique_qubits[0], unique_qubits[1]), dut_field, value, invalid, uncertainty)
        elif len(unique_qubits) == 1:
            _apply_qubit_metric(_qubit(qubits, unique_qubits[0]), dut_field, value, invalid, uncertainty)

    cz_edges = [e for e in edges.values() if e.cz_fidelity is not None]
    ro_qubits = [q for q in qubits.values() if q.readout_fidelity is not None]
    print(
        f"[calibration]   parsed {len(qubits)} qubits ({len(ro_qubits)} with readout fidelity), "
        f"{len(edges)} edges ({len(cz_edges)} with CZ fidelity), "
        f"{invalid_count}/{len(observations)} invalid observations"
    )
    if cz_edges:
        worst = min(cz_edges, key=lambda e: float(e.cz_fidelity))  # type: ignore[arg-type]
        best = max(cz_edges, key=lambda e: float(e.cz_fidelity))  # type: ignore[arg-type]
        print(
            f"[calibration]   CZ fidelity range: {worst.cz_fidelity:.4f} ({worst.name}) "
            f"– {best.cz_fidelity:.4f} ({best.name})"
        )

    return CalibrationSnapshot(
        source_path=str(source),
        sha256=hashlib.sha256(raw).hexdigest(),
        created_timestamp=payload.get("created_timestamp"),
        dut_label=payload.get("dut_label"),
        observation_count=len(observations),
        invalid_observation_count=invalid_count,
        qubits=dict(sorted(qubits.items(), key=lambda item: qubit_sort_key(item[0]))),
        edges=dict(sorted(edges.items(), key=lambda item: [qubit_sort_key(part) for part in item[0].split("__")])),
        metadata={
            "describes_id": payload.get("describes_id"),
            "observation_set_id": payload.get("observation_set_id"),
            "observation_set_type": payload.get("observation_set_type"),
            "end_timestamp": payload.get("end_timestamp"),
            "invalid": payload.get("invalid"),
        },
    )
