from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def _json_ready(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_json_ready(item) for item in value]
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


@dataclass(slots=True)
class BackendMetadata:
    name: str
    source_type: str
    num_qubits: int
    operation_names: list[str]
    coupling_map: list[list[int]]
    qubit_names: list[str]
    calibration_set_id: str | None = None
    architecture_summary: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class QubitCalibration:
    name: str
    readout_fidelity: float | None = None
    error_0_to_1: float | None = None
    error_1_to_0: float | None = None
    qndness: float | None = None
    repeatability: float | None = None
    t1_time: float | None = None
    t2_time: float | None = None
    t2_echo_time: float | None = None
    one_qubit_fidelity: float | None = None
    invalid: bool = False
    metrics: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class EdgeCalibration:
    name: str
    physical_qubits: tuple[str, str]
    cz_fidelity: float | None = None
    rb_fidelity: float | None = None
    irb_fidelity: float | None = None
    selected_metric_source: str | None = None
    raw_locus_orders: list[str] = field(default_factory=list)
    invalid: bool = False
    metrics: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class CalibrationSnapshot:
    source_path: str
    sha256: str
    created_timestamp: str | None
    dut_label: str | None
    observation_count: int
    invalid_observation_count: int
    qubits: dict[str, QubitCalibration]
    edges: dict[str, EdgeCalibration]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class PhysicalTopology:
    name: str
    nodes: list[str]
    edges: list[tuple[str, str]]
    qubit_calibrations: dict[str, QubitCalibration] = field(default_factory=dict)
    edge_calibrations: dict[str, EdgeCalibration] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class LogicalGraph:
    name: str
    family: str
    nodes: list[int]
    edges: list[tuple[int, int]]
    color_classes: tuple[list[int], list[int]]
    is_connected: bool
    is_two_colorable: bool
    is_star_like: bool

    @property
    def size(self) -> int:
        return len(self.nodes)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class LayoutCandidate:
    graph: LogicalGraph
    mapping: dict[int, str]
    physical_edges: list[tuple[str, str]]
    cost: float
    score_components: dict[str, float]
    layout_type: str = "custom"
    rejected: bool = False
    rejection_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class MeasurementSetting:
    name: str
    bases: dict[int, str]
    measured_color_class: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class MeasurementPlan:
    name: str
    settings: list[MeasurementSetting]
    mitigation: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class WitnessResult:
    name: str
    estimate: float
    lower_bound: float
    upper_bound: float
    threshold: float
    passed: bool
    confidence_level: float
    components: dict[str, Any]
    mitigation: str = "none"
    claim: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class GHZCircuitMetadata:
    n_qubits: int
    physical_qubits: list[str]
    root_logical_qubit: int
    root_physical_qubit: str
    entangling_edges: list[tuple[int, int]]
    physical_entangling_edges: list[tuple[str, str]]
    logical_to_physical: dict[int, str]
    cz_count: int
    estimated_cz_depth: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class NonlocalGameSetting:
    name: str
    input_bits: tuple[int, ...]
    bases: dict[int, str]
    expected_sign: int

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class NonlocalGamePlan:
    name: str
    n_qubits: int
    settings: list[NonlocalGameSetting]
    classical_threshold: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class PauliExpectationResult:
    pauli_string: str
    estimate: float | None
    lower_bound: float | None
    upper_bound: float | None
    shots: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class ParityGameSettingResult:
    setting_name: str
    input_bits: tuple[int, ...]
    shots: int
    wins: int
    win_rate: float | None
    lower_bound: float | None
    upper_bound: float | None
    expected_sign: int
    pauli_expectation: PauliExpectationResult
    counts: dict[str, int]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class ParityGameResult:
    backend: str
    mode: str
    live_job_ids: list[str]
    timestamp: str
    shots: int
    confidence: float
    n_qubits: int
    physical_qubits: list[str]
    game_name: str
    settings: list[ParityGameSettingResult]
    per_setting_counts: dict[str, dict[str, int]]
    per_setting_win_rate: dict[str, float | None]
    aggregate_win_rate: float | None
    lower_confidence_bound: float | None
    upper_confidence_bound: float | None
    classical_threshold: float
    claim_status: str
    claim_text: str
    pauli_expectations: dict[str, PauliExpectationResult] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))




__all__ = [
    "BackendMetadata",
    "QubitCalibration",
    "EdgeCalibration",
    "CalibrationSnapshot",
    "PhysicalTopology",
    "LogicalGraph",
    "LayoutCandidate",
    "MeasurementSetting",
    "MeasurementPlan",
    "WitnessResult",
    "GHZCircuitMetadata",
    "NonlocalGameSetting",
    "NonlocalGamePlan",
    "PauliExpectationResult",
    "ParityGameSettingResult",
    "ParityGameResult",
]


@dataclass(slots=True)
class ABRunSummary:
    """Summary of a paired custom-vs-baseline layout experiment.

    This is intentionally count/result based. It does not claim superiority from
    calibration numbers alone.
    """

    experiment_name: str
    backend: str
    graph_name: str
    shots_per_circuit: int
    custom_layout: dict[int, str]
    baseline_layout: dict[int, str]
    custom_result: dict[str, Any]
    baseline_result: dict[str, Any]
    delta_estimate: float | None = None
    delta_lower_bound: float | None = None
    conclusion: str = "not_evaluated"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))
