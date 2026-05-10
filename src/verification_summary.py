from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any

from src.project_types import ParityGameResult, WitnessResult


def _json_ready(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_json_ready(item) for item in value]
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if is_dataclass(value):
        return _json_ready(asdict(value))
    return value


@dataclass(slots=True)
class CertificateSummary:
    method: str
    claim_type: str
    role: str
    n_qubits: int | None
    graph_name: str | None
    estimate: float | None
    lower_bound: float | None
    upper_bound: float | None
    threshold: float | None
    margin: float | None
    passed: bool
    status: str
    claim: str | None
    notes: list[str] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


@dataclass(slots=True)
class FinalVerificationSummary:
    experiment_name: str
    backend: str | None
    primary_certificate: CertificateSummary | None
    certificates: list[CertificateSummary]
    diagnostics: list[CertificateSummary]
    proxies: list[CertificateSummary]
    final_passed: bool
    final_status: str
    final_claim: str | None
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _json_ready(asdict(self))


def _get(value: object, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _float_or_none(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bool(value: object) -> bool:
    return bool(value)


def _margin(lower_bound: object, threshold: object) -> float | None:
    lower = _float_or_none(lower_bound)
    limit = _float_or_none(threshold)
    if lower is None or limit is None:
        return None
    return lower - limit


def _graph_name(graph: object | None, metadata: dict[str, object] | None = None) -> str | None:
    name = _get(graph, "name")
    if name is not None:
        return str(name)
    if metadata:
        value = metadata.get("graph_name")
        if value is not None:
            return str(value)
    return None


def _n_qubits(
    *,
    graph: object | None = None,
    result: object | None = None,
    physical_qubits: list[str] | None = None,
    metadata: dict[str, object] | None = None,
    default: int | None = None,
) -> int | None:
    for value in (
        _get(result, "n_qubits"),
        _get(graph, "size"),
        len(_get(graph, "nodes", [])) if _get(graph, "nodes", None) is not None else None,
        len(physical_qubits) if physical_qubits else None,
        (metadata or {}).get("n_qubits") if metadata else None,
        default,
    ):
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _experiment_type(metadata: dict[str, object] | None) -> str:
    if not metadata:
        return ""
    value = metadata.get("experiment_type") or metadata.get("state_family") or metadata.get("family")
    return str(value or "").lower()


def _is_graph_state_experiment(
    *,
    graph_result: WitnessResult | None,
    graph: object | None,
    metadata: dict[str, object] | None,
) -> bool:
    experiment_type = _experiment_type(metadata)
    if any(term in experiment_type for term in ("graph", "stabilizer")):
        return True
    if any(term in experiment_type for term in ("ghz", "mermin", "parity", "bell")):
        return False
    return graph_result is not None or graph is not None


def _graph_certificate(
    result: WitnessResult,
    *,
    graph: object | None,
    physical_qubits: list[str] | None,
    metadata: dict[str, object] | None,
) -> CertificateSummary:
    margin = _margin(result.lower_bound, result.threshold)
    if result.passed:
        status = "validated"
    elif result.estimate > result.threshold:
        status = "suggestive"
    else:
        status = "no_claim"
    n_qubits = _n_qubits(graph=graph, result=result, physical_qubits=physical_qubits, metadata=metadata)
    claim = result.claim
    if result.passed and not claim:
        claim = (
            f"We certify graph-state entanglement across {n_qubits} connected qubits "
            "under the stated witness assumptions."
        )
    return CertificateSummary(
        method="Graph-state two-setting stabilizer witness",
        claim_type="biseparable_or_GME_graph_state_certificate",
        role="primary",
        n_qubits=n_qubits,
        graph_name=_graph_name(graph, metadata),
        estimate=result.estimate,
        lower_bound=result.lower_bound,
        upper_bound=result.upper_bound,
        threshold=result.threshold,
        margin=margin,
        passed=bool(result.passed),
        status=status,
        claim=claim if result.passed else None,
        notes=[
            "Primary certificate for connected two-colorable graph-state experiment.",
            "Criterion: LCB(P_A) + LCB(P_B) > 1.5.",
            *list(result.notes),
        ],
        metadata={"raw_result": result.to_dict(), **_json_ready(metadata or {})},
    )


def _bell_certificate(result: WitnessResult, *, primary: bool = False) -> CertificateSummary:
    return CertificateSummary(
        method="Bell-pair fidelity witness",
        claim_type="bell_pair_fidelity_witness",
        role="primary" if primary else "diagnostic",
        n_qubits=2,
        graph_name=None,
        estimate=result.estimate,
        lower_bound=result.lower_bound,
        upper_bound=result.upper_bound,
        threshold=result.threshold,
        margin=_margin(result.lower_bound, result.threshold),
        passed=bool(result.passed),
        status="certified_2qubit_entanglement" if result.passed else "no_2qubit_claim",
        claim=result.claim if result.passed else None,
        notes=[
            "Bell-pair witness certifies pairwise two-qubit entanglement only.",
            "It does not certify N-qubit multipartite entanglement.",
            *list(result.notes),
        ],
        metadata={"raw_result": result.to_dict()},
    )


def _ghz_certificate(result: WitnessResult, *, primary: bool = False, n_qubits: int | None = None) -> CertificateSummary:
    if result.passed:
        status = "validated"
    elif result.estimate > result.threshold:
        status = "suggestive"
    else:
        status = "no_claim"
    return CertificateSummary(
        method="GHZ fidelity witness",
        claim_type="ghz_fidelity_witness",
        role="primary" if primary else "diagnostic",
        n_qubits=n_qubits,
        graph_name=None,
        estimate=result.estimate,
        lower_bound=result.lower_bound,
        upper_bound=result.upper_bound,
        threshold=result.threshold,
        margin=_margin(result.lower_bound, result.threshold),
        passed=bool(result.passed),
        status=status,
        claim=result.claim if result.passed else None,
        notes=[
            "GHZ fidelity witness is state-family-specific.",
            *list(result.notes),
        ],
        metadata={"raw_result": result.to_dict()},
    )


def _parity_certificate(result: ParityGameResult, *, role: str = "diagnostic") -> CertificateSummary:
    estimate = result.aggregate_win_rate
    lower = result.lower_confidence_bound
    threshold = result.classical_threshold
    if result.shots <= 0 or estimate is None:
        status = "not_evaluated"
        passed = False
    elif lower is not None and lower > threshold:
        status = "diagnostic_only" if role == "diagnostic" else "validated"
        passed = True
    elif estimate > threshold:
        status = "suggestive"
        passed = False
    else:
        status = "no_claim"
        passed = False
    return CertificateSummary(
        method="3-qubit GHZ parity-game win probability",
        claim_type="three_qubit_nonlocal_game",
        role=role,
        n_qubits=result.n_qubits,
        graph_name=None,
        estimate=estimate,
        lower_bound=lower,
        upper_bound=result.upper_confidence_bound,
        threshold=threshold,
        margin=_margin(lower, threshold),
        passed=passed,
        status=status,
        claim=result.claim_text if passed and role != "diagnostic" else None,
        notes=[
            "This is a 3-qubit GHZ parity-game/nonlocality diagnostic.",
            "It must not be used as the primary certificate for a 12-qubit graph-state experiment.",
        ],
        metadata={"raw_result": result.to_dict(), "claim_status": result.claim_status, "claim_text": result.claim_text},
    )


def _stabilizer_checks_summary(checks: object) -> CertificateSummary:
    payload = _json_ready(checks)
    values = payload.values() if isinstance(payload, dict) else []
    estimates = [_float_or_none(_get(item, "estimate")) for item in values]
    estimates = [value for value in estimates if value is not None]
    estimate = sum(estimates) / len(estimates) if estimates else None
    return CertificateSummary(
        method="GHZ stabilizer checks",
        claim_type="ghz_stabilizer_diagnostic",
        role="diagnostic",
        n_qubits=None,
        graph_name=None,
        estimate=estimate,
        lower_bound=None,
        upper_bound=None,
        threshold=None,
        margin=None,
        passed=False,
        status="diagnostic_only",
        claim=None,
        notes=["Stabilizer checks are diagnostics unless connected to a formal witness bound."],
        metadata={"raw_result": payload},
    )


def _sampled_setting_summary(sampled: object) -> CertificateSummary:
    payload = _json_ready(sampled)
    measured = _get(payload, "measured_settings", _get(payload, "num_settings"))
    full = _get(payload, "full_settings", _get(payload, "full_game_settings"))
    lower = _float_or_none(
        _get(payload, "proxy_lower_bound", _get(payload, "ghz_fidelity_lcb_95", _get(payload, "lower_bound")))
    )
    estimate = _float_or_none(
        _get(payload, "proxy_estimate", _get(payload, "ghz_fidelity_estimate", _get(payload, "estimate")))
    )
    threshold = _float_or_none(_get(payload, "threshold", 0.5))
    subset_bound = bool(_get(payload, "subset_specific_bound", False))
    full_setting = bool(_get(payload, "is_full_game", False))
    try:
        full_setting = full_setting or (int(measured) >= int(full))
    except (TypeError, ValueError):
        pass
    passed_proxy = bool(_get(payload, "passed", False))
    if lower is not None and threshold is not None:
        passed_proxy = lower > threshold
    if full_setting and (subset_bound or bool(_get(payload, "uses_full_bound", full_setting))) and passed_proxy:
        status = "full_setting_claim"
    elif passed_proxy:
        status = "sampled_proxy_only"
    else:
        status = "no_claim"
    return CertificateSummary(
        method="Sampled GHZ/Mermin settings",
        claim_type="sampled_mermin_proxy",
        role="proxy",
        n_qubits=_get(payload, "n"),
        graph_name=None,
        estimate=estimate,
        lower_bound=lower,
        upper_bound=_float_or_none(_get(payload, "proxy_upper_bound", _get(payload, "ghz_fidelity_ucb_95", _get(payload, "upper_bound")))),
        threshold=threshold,
        margin=_margin(lower, threshold),
        passed=passed_proxy,
        status=status,
        claim="All required settings passed the supplied bound." if status == "full_setting_claim" else None,
        notes=["Sampled settings require a subset-specific bound for rigorous certification."],
        metadata={"raw_result": payload},
    )


def _selector_metadata(candidate: object | None, calibration_summary: dict[str, object] | None) -> dict[str, object]:
    metadata: dict[str, object] = {}
    if candidate is not None:
        payload = _json_ready(candidate)
        score_components = _get(payload, "score_components", {}) or {}
        mapping = _get(payload, "mapping")
        physical_edges = _get(payload, "physical_edges")
        metadata.update(
            {
                "selected_physical_qubits": list(mapping.values()) if isinstance(mapping, dict) else _get(payload, "path"),
                "selected_physical_edges": physical_edges,
                "raw_candidate": payload,
            }
        )
        if isinstance(score_components, dict):
            metadata.update(score_components)
        elif isinstance(payload, dict):
            metadata.update(payload)
    if calibration_summary:
        metadata.update(_json_ready(calibration_summary))
    return metadata


def _selector_summary(candidate: object | None, calibration_summary: dict[str, object] | None) -> CertificateSummary | None:
    metadata = _selector_metadata(candidate, calibration_summary)
    if not metadata:
        return None
    expected = _float_or_none(
        metadata.get("expected_stabilizer_witness_proxy")
        or metadata.get("expected_witness_proxy")
        or metadata.get("calibration_predicted_margin")
    )
    return CertificateSummary(
        method="Selector/calibration layout prior",
        claim_type="calibration_layout_prior",
        role="proxy",
        n_qubits=None,
        graph_name=None,
        estimate=expected,
        lower_bound=None,
        upper_bound=None,
        threshold=None,
        margin=None,
        passed=False,
        status="suggestive" if expected is not None else "not_evaluated",
        claim=None,
        notes=[
            "Calibration metrics are used to choose layouts and explain risk. They are not experimental certificates."
        ],
        metadata=metadata,
    )


def _ab_summary(ab_summary: object) -> CertificateSummary:
    payload = _json_ready(ab_summary)
    custom = _get(payload, "custom_result", {}) or {}
    baseline = _get(payload, "baseline_result", {}) or {}
    custom_lower = _float_or_none(_get(custom, "lower_bound"))
    baseline_upper = _float_or_none(_get(baseline, "upper_bound"))
    delta_lcb = _float_or_none(_get(payload, "delta_lower_bound", _get(payload, "delta_lcb")))
    delta = _float_or_none(_get(payload, "delta_estimate", _get(payload, "delta")))
    statistically_better = False
    if custom_lower is not None and baseline_upper is not None:
        statistically_better = custom_lower > baseline_upper
    elif delta_lcb is not None:
        statistically_better = delta_lcb > 0.0
    if statistically_better:
        status = "statistically_better"
        claim = "Custom layout witness result is statistically better than the baseline under the reported intervals."
        passed = True
    elif delta is not None and delta > 0.0:
        status = "suggestive"
        claim = None
        passed = False
    else:
        status = "not_better"
        claim = None
        passed = False
    return CertificateSummary(
        method="Layout selector A/B comparison",
        claim_type="layout_selector_ab_comparison",
        role="ab_comparison",
        n_qubits=None,
        graph_name=_get(payload, "graph_name"),
        estimate=delta,
        lower_bound=delta_lcb,
        upper_bound=None,
        threshold=0.0,
        margin=delta_lcb,
        passed=passed,
        status=status,
        claim=claim,
        notes=list(_get(payload, "notes", [])),
        metadata={
            "custom_witness_estimate": _get(custom, "estimate"),
            "custom_witness_lower_bound": custom_lower,
            "baseline_witness_estimate": _get(baseline, "estimate"),
            "baseline_witness_upper_bound": baseline_upper,
            "delta": delta,
            "delta_lcb": delta_lcb,
            "conclusion": _get(payload, "conclusion"),
            "raw_result": payload,
        },
    )


def _transpile_summary(transpile_diagnostics: dict[str, object]) -> CertificateSummary:
    return CertificateSummary(
        method="Transpile diagnostics",
        claim_type="transpile_diagnostics",
        role="diagnostic",
        n_qubits=None,
        graph_name=None,
        estimate=None,
        lower_bound=None,
        upper_bound=None,
        threshold=None,
        margin=None,
        passed=False,
        status="diagnostic_only",
        claim=None,
        notes=["Transpile diagnostics describe circuit preservation risk; they are not entanglement certificates."],
        metadata={"raw_result": _json_ready(transpile_diagnostics)},
    )


def _has_swap_or_unexpected_routing(transpile_diagnostics: dict[str, object] | None) -> bool:
    if not transpile_diagnostics:
        return False
    payload = _json_ready(transpile_diagnostics)
    if bool(_get(payload, "has_any_swap", False)) or bool(_get(payload, "unexpected_routing", False)):
        return True
    circuits = _get(payload, "circuits", None) or payload
    if isinstance(circuits, list):
        for item in circuits:
            ops = _get(item, "operations", _get(item, "ops", {})) or {}
            if bool(_get(item, "has_swap", False)) or (isinstance(ops, dict) and int(ops.get("swap", 0) or 0) > 0):
                return True
    return False


def _selector_has_expected_proxy(selector_candidate: object | None, calibration_summary: dict[str, object] | None) -> bool:
    metadata = _selector_metadata(selector_candidate, calibration_summary)
    keys = {
        "expected_stabilizer_witness_proxy",
        "expected_witness_proxy",
        "calibration_predicted_margin",
    }
    return any(key in metadata and metadata[key] is not None for key in keys)


def build_final_entanglement_verification_summary(
    *,
    experiment_name: str,
    backend: str | None = None,
    graph_result: WitnessResult | None = None,
    bell_results: list[WitnessResult] | None = None,
    ghz_result: WitnessResult | None = None,
    parity_result: ParityGameResult | None = None,
    ghz_stabilizer_checks: object | None = None,
    sampled_setting_claim: object | None = None,
    ab_summary: object | None = None,
    selector_candidate: object | None = None,
    transpile_diagnostics: dict[str, object] | None = None,
    calibration_summary: dict[str, object] | None = None,
    graph: object | None = None,
    physical_qubits: list[str] | None = None,
    metadata: dict[str, object] | None = None,
) -> FinalVerificationSummary:
    metadata = dict(metadata or {})
    bell_results = list(bell_results or [])
    warnings: list[str] = []
    certificates: list[CertificateSummary] = []
    diagnostics: list[CertificateSummary] = []
    proxies: list[CertificateSummary] = []
    primary: CertificateSummary | None = None

    experiment_type = _experiment_type(metadata)
    is_graph_state = _is_graph_state_experiment(graph_result=graph_result, graph=graph, metadata=metadata)

    if graph_result is not None:
        primary = _graph_certificate(graph_result, graph=graph, physical_qubits=physical_qubits, metadata=metadata)
        certificates.append(primary)
    elif is_graph_state:
        warnings.append(
            "Graph-state experiment has no graph-state witness result; final graph-state entanglement claim cannot be made."
        )

    if ghz_result is not None:
        ghz_primary = primary is None and "ghz" in experiment_type and not is_graph_state
        cert = _ghz_certificate(
            ghz_result,
            primary=ghz_primary,
            n_qubits=_n_qubits(graph=graph, physical_qubits=physical_qubits, metadata=metadata),
        )
        if ghz_primary:
            primary = cert
            certificates.append(cert)
        else:
            diagnostics.append(cert)

    explicit_bell = "bell" in experiment_type and not is_graph_state
    for index, result in enumerate(bell_results):
        bell_primary = primary is None and explicit_bell and index == 0
        cert = _bell_certificate(result, primary=bell_primary)
        if bell_primary:
            primary = cert
            certificates.append(cert)
        else:
            diagnostics.append(cert)

    if parity_result is not None:
        explicit_parity = (
            primary is None
            and any(term in experiment_type for term in ("parity", "nonlocal"))
            and parity_result.n_qubits == 3
            and not is_graph_state
        )
        cert = _parity_certificate(parity_result, role="primary" if explicit_parity else "diagnostic")
        if explicit_parity:
            primary = cert
            certificates.append(cert)
        else:
            diagnostics.append(cert)
        if graph_result is not None:
            warnings.append(
                "Parity-game result is a secondary diagnostic and is not the primary graph-state certificate."
            )

    graph_n = _n_qubits(graph=graph, physical_qubits=physical_qubits, metadata=metadata)
    if parity_result is not None and parity_result.n_qubits == 3 and graph_n is not None and graph_n > 3:
        warnings.append(
            f"3-qubit parity-game win probability cannot certify {graph_n}-qubit graph-state entanglement."
        )

    if ghz_stabilizer_checks is not None:
        diagnostics.append(_stabilizer_checks_summary(ghz_stabilizer_checks))

    if sampled_setting_claim is not None:
        sampled = _sampled_setting_summary(sampled_setting_claim)
        proxies.append(sampled)
        if sampled.status == "sampled_proxy_only":
            warnings.append(
                "Sampled GHZ/Mermin settings are proxy evidence unless a subset-specific bound was computed before execution."
            )

    selector_proxy = _selector_summary(selector_candidate, calibration_summary)
    if selector_proxy is not None:
        proxies.append(selector_proxy)
    if _selector_has_expected_proxy(selector_candidate, calibration_summary):
        warnings.append(
            "Selector/calibration scores are layout priors, not experimental entanglement certificates."
        )

    if transpile_diagnostics is not None:
        diagnostics.append(_transpile_summary(transpile_diagnostics))
    if _has_swap_or_unexpected_routing(transpile_diagnostics):
        warnings.append(
            "Transpilation changed the intended circuit structure; witness interpretation may be invalid unless validated."
        )

    if ab_summary is not None:
        diagnostics.append(_ab_summary(ab_summary))

    if primary is None:
        final_status = "NOT EVALUATED" if not certificates and not diagnostics and not proxies else "THRESHOLD NOT MET"
        final_passed = False
        final_claim = None
    elif primary.passed:
        final_status = "THRESHOLD PASSED"
        final_passed = True
        final_claim = primary.claim
    elif primary.status == "suggestive":
        final_status = "SUGGESTIVE ONLY"
        final_passed = False
        final_claim = None
    else:
        final_status = "THRESHOLD NOT MET"
        final_passed = False
        final_claim = None

    return FinalVerificationSummary(
        experiment_name=experiment_name,
        backend=backend,
        primary_certificate=primary,
        certificates=certificates,
        diagnostics=diagnostics,
        proxies=proxies,
        final_passed=final_passed,
        final_status=final_status,
        final_claim=final_claim,
        warnings=warnings,
        metadata={
            **metadata,
            "physical_qubits": list(physical_qubits or []),
            "graph_state_experiment": is_graph_state,
        },
    )


def _format_number(value: float | None) -> str:
    if value is None:
        return "not evaluated"
    return f"{value:.6f}"


def _render_item(item: CertificateSummary) -> list[str]:
    lines = [
        f"- **{item.method}** ({item.role}, {item.status})",
        f"  - Claim type: `{item.claim_type}`",
    ]
    if item.n_qubits is not None:
        lines.append(f"  - Qubits: {item.n_qubits}")
    if item.estimate is not None or item.lower_bound is not None or item.threshold is not None:
        lines.append(
            "  - Result: "
            f"estimate={_format_number(item.estimate)}, "
            f"lower_bound={_format_number(item.lower_bound)}, "
            f"threshold={_format_number(item.threshold)}, "
            f"margin={_format_number(item.margin)}"
        )
    if item.claim:
        lines.append(f"  - Claim: {item.claim}")
    if item.claim_type == "calibration_layout_prior":
        selected = item.metadata.get("selected_physical_qubits")
        edges = item.metadata.get("selected_physical_edges")
        expected = (
            item.metadata.get("expected_stabilizer_witness_proxy")
            or item.metadata.get("expected_witness_proxy")
            or item.metadata.get("calibration_predicted_margin")
        )
        if selected:
            lines.append(f"  - Selected physical qubits: {selected}")
        if edges:
            lines.append(f"  - Selected physical edges: {edges}")
        if expected is not None:
            lines.append(f"  - Expected witness proxy: {expected}")
    if item.claim_type == "layout_selector_ab_comparison":
        conclusion = item.metadata.get("conclusion")
        if conclusion is not None:
            lines.append(f"  - Conclusion: {conclusion}")
    for note in item.notes:
        lines.append(f"  - Note: {note}")
    return lines


def render_final_verification_markdown(summary: FinalVerificationSummary) -> str:
    lines: list[str] = [
        "## Final judgement",
        "",
        f"Status: {summary.final_status}",
        "",
    ]
    primary = summary.primary_certificate
    if primary is None:
        lines.append("Primary certificate: not evaluated")
        lines.append("")
        lines.append("Claim: No entanglement certification claim is made.")
    else:
        lines.append(f"Primary certificate: {primary.method}")
        lines.append("")
        if primary.claim_type == "biseparable_or_GME_graph_state_certificate":
            lines.extend([
                "Criterion:",
                "LCB95(P_A) + LCB95(P_B) > 1.5",
                "",
            ])
        lines.extend([
            "Result:",
            f"Estimate = {_format_number(primary.estimate)}",
            f"Lower bound = {_format_number(primary.lower_bound)}",
            f"Threshold = {_format_number(primary.threshold)}",
            f"Margin = {_format_number(primary.margin)}",
            "",
        ])
        if summary.final_claim:
            lines.extend(["Claim:", summary.final_claim])
        else:
            lines.append("Claim: No entanglement certification claim is made.")

    parity_passed = any(item.claim_type == "three_qubit_nonlocal_game" and item.passed for item in summary.diagnostics)
    graph_primary_failed = (
        primary is not None
        and primary.claim_type == "biseparable_or_GME_graph_state_certificate"
        and not primary.passed
    )
    if parity_passed and graph_primary_failed:
        n_qubits = primary.n_qubits or "N"
        lines.extend(
            [
                "",
                f"The 3-qubit parity-game diagnostic passed, but this does not certify the {n_qubits}-qubit graph-state experiment. Final graph-state status: THRESHOLD NOT MET.",
            ]
        )

    lines.extend(["", "## Primary certificate", ""])
    if primary is None:
        lines.append("- Not evaluated.")
    else:
        lines.extend(_render_item(primary))

    non_ab_diagnostics = [item for item in summary.diagnostics if item.role != "ab_comparison"]
    lines.extend(["", "## Secondary diagnostics", ""])
    if non_ab_diagnostics:
        for item in non_ab_diagnostics:
            lines.extend(_render_item(item))
    else:
        lines.append("- None.")

    lines.extend(["", "## Proxy/layout/calibration evidence", ""])
    if summary.proxies:
        for item in summary.proxies:
            lines.extend(_render_item(item))
    else:
        lines.append("- None.")

    ab_items = [item for item in summary.diagnostics + summary.certificates + summary.proxies if item.role == "ab_comparison"]
    lines.extend(["", "## A/B comparison", ""])
    if ab_items:
        for item in ab_items:
            lines.extend(_render_item(item))
    else:
        lines.append("- Not evaluated.")

    lines.extend(["", "## Warnings and limitations", ""])
    if summary.warnings:
        for warning in summary.warnings:
            lines.append(f"- {warning}")
    else:
        lines.append("- None.")

    return "\n".join(lines)


__all__ = [
    "CertificateSummary",
    "FinalVerificationSummary",
    "build_final_entanglement_verification_summary",
    "render_final_verification_markdown",
]
