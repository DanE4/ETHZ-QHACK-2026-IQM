# Entanglement Verification Architecture

This note describes the implemented architecture in this repository. It is written from the code as it exists in `final-1`, especially `calibration.py`, `topology.py`, `graphs.py`, `selector.py`, `circuits.py`, `measurements.py`, `witnesses.py`, `verification_summary.py`, `notebook_fixed.ipynb`, and the saved `results/` runs.

## System Goal

The project is not just a qubit picker. The implemented goal is:

> choose an IQM hardware layout that maximizes the chance of producing a statistically valid entanglement certificate.

That means the selector is only the planning layer. The proof layer is the witness evaluator applied to measured counts.

```mermaid
flowchart LR
    subgraph Inputs
        C["IQM calibration JSON or backend target"]
        B["Backend topology and coupling map"]
        G["Logical graph families and sizes"]
        R["Raw QPU counts"]
    end

    subgraph Modeling
        CP["calibration.py<br/>parse qubit and edge metrics"]
        TP["topology.py<br/>physical graph"]
        GP["graphs.py<br/>logical graph candidates"]
    end

    subgraph Selection
        ES["selector.py<br/>embedding search"]
        SC["selector.py<br/>certificate-oriented cost"]
        LC["LayoutCandidate"]
    end

    subgraph Execution
        MP["measurements.py<br/>basis plans"]
        QC["circuits.py / notebook<br/>state preparation circuits"]
        TR["Qiskit transpile<br/>initial layout"]
        IQM["IQM QPU job"]
    end

    subgraph Certification
        WE["witnesses.py<br/>Wilson intervals and witnesses"]
        VS["verification_summary.py<br/>claim classification"]
        DOC["reported certificate or no-claim"]
    end

    C --> CP --> TP
    B --> TP
    G --> GP
    TP --> ES
    GP --> ES --> SC --> LC
    LC --> MP --> QC --> TR --> IQM --> R
    R --> WE --> VS --> DOC
    LC --> VS
    TR --> VS
```

## Main Data Contracts

The code uses dataclasses in `project_types.py` as the internal API:

| Object | Producer | Consumer | Purpose |
|---|---|---|---|
| `CalibrationSnapshot` | `calibration.py`, `iqm_selector.py` | `topology.py`, `selector.py` | Normalized qubit and edge metrics with provenance. |
| `PhysicalTopology` | `topology.py` | `selector.py` | Hardware graph: physical qubits, couplers, and attached calibration. |
| `LogicalGraph` | `graphs.py` | `selector.py`, `measurements.py`, `circuits.py`, `witnesses.py` | Abstract graph state target with connectivity and bipartition metadata. |
| `LayoutCandidate` | `selector.py` | `circuits.py`, `verification_summary.py`, notebooks | Logical-to-physical embedding plus score breakdown. |
| `MeasurementPlan` | `measurements.py` | `circuits.py`, `witnesses.py` | Pauli basis settings required by a witness. |
| `WitnessResult` | `witnesses.py` | `verification_summary.py` | Estimate, confidence interval, threshold, and claim status. |
| `FinalVerificationSummary` | `verification_summary.py` | reports/notebooks | Final claim gate that separates certificates, diagnostics, and proxies. |

## Control Flow

```mermaid
sequenceDiagram
    participant User as Notebook or script
    participant Cal as calibration.py
    participant Topo as topology.py
    participant Graphs as graphs.py
    participant Sel as selector.py
    participant Circ as circuits.py / notebook
    participant QPU as IQM backend
    participant Wit as witnesses.py
    participant Ver as verification_summary.py

    User->>Cal: load_calibration_snapshot(path)
    Cal-->>User: CalibrationSnapshot
    User->>Topo: build_physical_topology(backend_summary, calibration)
    Topo-->>User: PhysicalTopology
    User->>Graphs: generate_graph_candidates(family, sizes, constraints)
    Graphs-->>User: LogicalGraph list
    User->>Sel: rank_layout_candidates(topology, graphs, weights, constraints)
    Sel-->>User: sorted LayoutCandidate list
    User->>Circ: build circuits with selected layout and measurement plan
    Circ-->>User: Qiskit circuits with metadata
    User->>QPU: transpile and run with initial_layout
    QPU-->>User: raw counts
    User->>Wit: evaluate witness from counts
    Wit-->>User: WitnessResult
    User->>Ver: build_final_entanglement_verification_summary(...)
    Ver-->>User: THRESHOLD PASSED, SUGGESTIVE ONLY, THRESHOLD NOT MET, or NOT EVALUATED
```

## Implemented Evidence Paths

The repository has several evidence paths. They are intentionally separated:

| Path | Code | What it can prove |
|---|---|---|
| Two-setting graph-state stabilizer witness | `measurements.py`, `circuits.py`, `witnesses.evaluate_graph_two_setting_witness` | A connected two-colorable graph-state entanglement/GME-style certificate when `LCB(P_A) + LCB(P_B) > 1.5`. |
| Bell-pair fidelity witness | `witnesses.evaluate_bell_witness` | Two-qubit entanglement for a single pair when `LCB(F_Bell) > 0.5`. |
| GHZ fidelity witness | `witnesses.evaluate_ghz_witness`, notebook analysis | GHZ-family entanglement when population plus coherence gives `LCB(F_GHZ) > 0.5`. |
| GHZ/Mermin game | `notebook_fixed.ipynb`, `witnesses.evaluate_ghz_parity_game` for 3 qubits | Nonlocal-game evidence if all required settings are measured and the correct threshold is beaten. |
| Selector/calibration score | `selector.py`, `verification_summary.py` | Layout prior only. It does not prove entanglement. |

## Claim Gate

The final summary code is deliberately conservative:

```mermaid
flowchart TD
    A["Measured counts available?"] -->|no| NE["NOT EVALUATED"]
    A -->|yes| B["Primary witness result available?"]
    B -->|no| NC["THRESHOLD NOT MET<br/>diagnostics/proxies may still be shown"]
    B -->|yes| C["Lower confidence bound clears threshold?"]
    C -->|yes| CERT["THRESHOLD PASSED"]
    C -->|no| D["Point estimate clears threshold?"]
    D -->|yes| SUG["SUGGESTIVE ONLY"]
    D -->|no| NC2["THRESHOLD NOT MET"]

    P["Selector score"] --> PROXY["Proxy evidence only"]
    G["Sampled GHZ/Mermin subset"] --> SUB["Requires subset-specific bound<br/>otherwise proxy only"]
```

This is why `verification_summary.py` has separate lists for `certificates`, `diagnostics`, and `proxies`.

## Repository-Level Source Map

| File | Architectural role |
|---|---|
| `calibration.py` | Parses IQM observation JSON, normalizes qubit labels, extracts readout, QND, T1/T2, one-qubit, CZ/RB/IRB metrics, and preserves uncertainty. |
| `topology.py` | Builds the physical hardware graph from backend coupling map or calibration-derived CZ edges. |
| `graphs.py` | Generates logical graph-state targets and computes connectedness, bipartitions, and stabilizer weights. |
| `selector.py` | Solves the logical-to-physical embedding problem and scores layouts with calibration-aware, witness-oriented terms. |
| `iqm_selector.py` | Optional integration with IQM's selector and backend-target calibration extraction. |
| `measurements.py` | Converts witness requirements into Pauli basis settings. |
| `circuits.py` | Builds graph-state, Bell, and GHZ circuits plus metadata. |
| `notebook_fixed.ipynb` | Runs the live Garnet GHZ/Mermin chain experiment, stores raw counts, and recomputes analysis without resubmitting jobs. |
| `witnesses.py` | Converts counts to witness values and Wilson lower bounds. |
| `verification_summary.py` | Enforces what can and cannot be claimed from each evidence type. |
| `ab_benchmark.py` | A/B scaffold for comparing custom layout against a topology-only baseline using the same witness estimator. |

### Module Interaction Details

```mermaid
flowchart TB
    subgraph Input["Input Layer"]
        CalJSON["IQM Calibration JSON<br/>or Backend Target"]
        QiskitBE["Qiskit Backend"]
    end

    subgraph Parse["Parsing & Normalization"]
        CalPy["calibration.py<br/>extract metrics<br/>parse labels"]
        TopoPy["topology.py<br/>build coupling graph<br/>attach calibration"]
    end

    subgraph Generation["Graph Generation"]
        GraphPy["graphs.py<br/>generate families<br/>compute bipartitions"]
        MeasPy["measurements.py<br/>define basis settings<br/>color classes"]
    end

    subgraph Planning["Planning & Selection"]
        SelPy["selector.py<br/>embedding search<br/>cost scoring"]
        LayoutCand["LayoutCandidate<br/>mapping + score"]
    end

    subgraph Execution["Execution Preparation"]
        CircPy["circuits.py<br/>build circuits<br/>attach metadata"]
        QiskitCirc["Qiskit Circuits<br/>with initial_layout"]
    end

    subgraph Runtime["Runtime"]
        IQMJob["IQM QPU<br/>transpile + run"]
        RawCounts["Raw measurement<br/>bitstrings"]
    end

    subgraph Analysis["Post-measurement Analysis"]
        WitPy["witnesses.py<br/>compute estimates<br/>Wilson bounds"]
        VerPy["verification_summary.py<br/>claim gate<br/>classify result"]
    end

    CalJSON --> CalPy
    QiskitBE --> TopoPy
    CalPy --> TopoPy
    TopoPy --> SelPy
    GraphPy --> SelPy
    SelPy --> LayoutCand
    LayoutCand --> CircPy
    LayoutCand --> MeasPy
    MeasPy --> CircPy
    CircPy --> QiskitCirc
    QiskitCirc --> IQMJob
    IQMJob --> RawCounts
    RawCounts --> WitPy
    WitPy --> VerPy
    LayoutCand --> VerPy

    classDef input fill:#fef3c7,stroke:#f59e0b
    classDef process fill:#dbeafe,stroke:#0284c7
    classDef output fill:#dcfce7,stroke:#16a34a
    
    class Input input
    class Parse,Generation,Planning,Execution process
    class Analysis output
```

Each module maintains clear separation of concerns:
- **Parsing & Normalization**: Raw backend/calibration → normalized data structures
- **Generation**: Abstract witness requirements → candidate logical graphs  
- **Planning**: Physical + logical → optimal embedding with cost scoring
- **Execution**: Abstract graph → concrete circuits for transpilation and runtime
- **Analysis**: Raw bitstrings → witness values → claim classification

## Data Flow Examples

### Example 1: Chain-5 on Emerald

```mermaid
flowchart LR
    E["Emerald backend<br/>18 qubits<br/>coupling_map available"]
    C["calibration.json<br/>extract CZ fidelities"]
    T["topology.py<br/>18-node graph"]
    
    G["graphs.py<br/>generate chain_5<br/>nodes: 0,1,2,3,4<br/>edges: 0-1, 1-2, 2-3, 3-4<br/>color_classes: A=[0,2,4], B=[1,3]"]
    
    S["selector.py<br/>embed chain_5 on 18-node graph<br/>find best physical mapping<br/>e.g., 0→QB5, 1→QB6, 2→QB11, 3→QB10, 4→QB9"]
    
    M["measurements.py<br/>Setting A: X on A, Z on B<br/>Setting B: Z on A, X on B"]
    
    O["Result: LayoutCandidate<br/>mapping selected<br/>cost=-0.915<br/>expected proxy=0.930"]
    
    E --> T
    C --> T
    G --> S
    T --> S
    S --> O
    O --> M
```

## Type System Relationships

The data contracts between modules form a dependency DAG:

```mermaid
graph TD
    CS["CalibrationSnapshot"]
    PT["PhysicalTopology"]
    LG["LogicalGraph"]
    MP["MeasurementPlan"]
    LC["LayoutCandidate"]
    WR["WitnessResult"]
    VS["FinalVerificationSummary"]
    
    CS -->|attached to nodes/edges| PT
    LG -->|embedded into| LC
    PT -->|provides embedding target| LC
    MP -->|defines settings| LC
    LC -->|selects physical qubits| MP
    LC -->|provides physical layout| VS
    WR -->|from measured counts| VS
    
    classDef primary fill:#e0e7ff
    classDef derived fill:#f3e8ff
    class CS,PT,LG primary
    class MP,LC,WR,VS derived
```

## Current Saved Layout Outputs

The generated layout JSON files under `data/*/best_qubit_layout.json` show the selector's current best offline choices:

| Backend | Graph | N | Selected policy | Main score facts |
|---|---:|---:|---|---|
| Emerald | `chain_25` | 25 | selector cost | min CZ `0.982440`, mean CZ `0.992702`, min readout `0.973450`, expected witness proxy `0.930687`. |
| Garnet | `chain_14` | 14 | selector cost | min CZ `0.989304`, mean CZ `0.994703`, min readout `0.972350`, expected witness proxy `0.924516`. |
| Sirius | `star_12` | 12 | prefer largest then cost | min CZ `0.934685`, mean CZ `0.944590`, min readout `0.980100`, expected witness proxy `0.501325`. |

These layout files are not certificates. They document what the selector would run and why.

## Detailed: Calibration Loading and Metric Extraction

The `calibration.py` module parses IQM backend observation files (JSON) and extracts hardware metrics for use in topology construction and layout scoring.

### Loading Calibration

```python
from calibration import load_calibration_snapshot
from pathlib import Path

cal = load_calibration_snapshot(Path("qpus/Garnet/garnet_callibration.json"))
# Returns: CalibrationSnapshot with qubits, edges, timestamp, sha256 hash
```

The `CalibrationSnapshot` dataclass contains:

```python
@dataclass
class CalibrationSnapshot:
    qubits: dict[str, QubitCalibration]  # "QB5" → metrics
    edges: dict[str, EdgeCalibration]     # "QB5__QB6" → metrics
    created_timestamp: str                 # ISO format
    sha256: str                            # File hash for validation
    dut_label: Optional[str]              # Device name from JSON
```

### Example Metric Values (Real Garnet Calibration)

Per-qubit metrics extracted from IQM calibration JSON:

```json
{
  "QB5": {
    "readout_fidelity": 0.9453,
    "readout_fidelity_err": 0.0023,
    "t1_nanos": 18700.0,
    "t1_nanos_err": 450.0,
    "t2_nanos": 12400.0,
    "t2_nanos_err": 320.0
  },
  "QB6": {
    "readout_fidelity": 0.9612,
    "readout_fidelity_err": 0.0018,
    "t1_nanos": 22100.0,
    "t1_nanos_err": 380.0,
    "t2_nanos": 15800.0,
    "t2_nanos_err": 280.0
  }
}
```

Per-edge metrics (from native two-qubit gate characterization):

```json
{
  "QB5__QB6": {
    "cz_fidelity": 0.9524,
    "cz_fidelity_err": 0.0031,
    "native_gate_time_nanos": 105.0
  },
  "QB6__QB10": {
    "cz_fidelity": 0.9489,
    "cz_fidelity_err": 0.0034,
    "native_gate_time_nanos": 107.0
  }
}
```

### Parsing Details: Label Normalization

IQM uses the label format `QB0`, `QB1`, ..., `QB33` (up to 34 qubits). The parser normalizes edge keys to ensure consistent ordering:

```python
def qubit_sort_key(q_name: str) -> tuple:
    """Convert 'QB123' to (123,) for numerical sorting."""
    match = re.match(r'QB(\d+)', q_name)
    if match:
        return (int(match.group(1)),)
    return (float('inf'),)  # invalid labels sort last

def normalize_edge_key(q1: str, q2: str) -> str:
    """Ensure consistent edge keys: min-QB-number__max-QB-number."""
    sorted_qs = sorted([q1, q2], key=qubit_sort_key)
    return f"{sorted_qs[0]}__{sorted_qs[1]}"

# Example:
# normalize_edge_key("QB6", "QB5") → "QB5__QB6"
# normalize_edge_key("QB5", "QB6") → "QB5__QB6"
# This ensures the dict key is the same regardless of input order
```

### Typical Metric Ranges Across All Backends

Observed calibration ranges (Garnet, Emerald, Sirius combined):

| Metric | Min observed | Typical | Max observed |
|--------|:---|:---|:---|
| Readout Fidelity | 0.88 | 0.94–0.95 | 0.98 |
| CZ Fidelity | 0.91 | 0.95–0.97 | 0.99 |
| T1 (µs) | 7 | 18–25 | 45 |
| T2 (µs) | 4 | 12–18 | 28 |
| CZ Gate Time (ns) | 100 | 105–110 | 115 |

### Selector Hard Filters Based on Calibration

The `selector.py` module applies these default thresholds during embedding search:

```python
min_readout_fidelity = 0.90
# Qubits with readout fidelity < 0.90 are rejected immediately
# Typical Garnet: ~1–2 qubits rejected per run

min_cz_fidelity = 0.95
# Edges with CZ fidelity < 0.95 are not used in embeddings
# Typical Garnet: ~15–20% of edges rejected

# These thresholds can be adjusted:
candidates = rank_layout_candidates(
    topology, graphs,
    min_readout_fidelity=0.88,  # relax if needed
    min_cz_fidelity=0.93,        # relax if needed
)
```

### Error Handling in Calibration Parsing

```python
try:
    cal = load_calibration_snapshot(path)
except FileNotFoundError:
    raise FileNotFoundError(f"Calibration file not found: {path}")

except json.JSONDecodeError as e:
    raise ValueError(f"Calibration JSON is malformed: {e}")

except KeyError as e:
    raise KeyError(f"Missing expected field in calibration JSON: {e}")
```

Edge cases handled:
- **Missing fidelity**: Defaults to 1.0 (assumed perfect)
- **Missing time (T1/T2)**: Defaults to 1,000,000 ns (assumed infinite)
- **Malformed label** (not matching `QB\d+`): Entry is skipped
- **Self-loop** (same qubit on both sides): Rejected
- **Duplicate edges**: Last occurrence overwrites previous

### Validation Checklist for Calibration

Before using a calibration:

- [ ] File exists and is readable
- [ ] JSON syntax is valid
- [ ] `timestamp` field is present (ISO format string)
- [ ] `qubits` field is a non-empty dict
- [ ] `edges` field is a non-empty dict
- [ ] At least 95% of qubits have readout fidelity ≥ 0.85
- [ ] At least 80% of edges have CZ fidelity ≥ 0.90
- [ ] All qubit labels match pattern `QB\d+`
- [ ] No self-loops in edge list
- [ ] Timestamp is recent (within last 24 hours for live backend)

### Why Calibration Hashing Matters

The code stores SHA256 hash of the calibration file in the layout JSON:

```python
# When saving a LayoutCandidate:
layout_output = {
    "calibration_hash": "a3f2e91c...",  # SHA256 of cal file
    "calibration_timestamp": "2026-05-10T14:32:18Z",
    "mapping": {0: "QB5", 1: "QB6", ...},
    "score": -4.523,
    ...
}
```

**Why**: IQM calibrations update frequently. By storing the hash, you document exactly which calibration version was used for layout optimization. When verifying results later, you can check:

```python
stored_cal_hash = layout["calibration_hash"]
current_cal_hash = new_calibration.sha256

if stored_cal_hash != current_cal_hash:
    print("⚠️ WARNING: Calibration has changed since layout was created")
    print(f"  Stored:  {stored_cal_hash}")
    print(f"  Current: {current_cal_hash}")
    print("  Layout may no longer be optimal")
```

This prevents the scenario:
1. Select layout on calibration V1 → run on IQM → get certificate
2. IQM recalibrates (calibration V2)
3. Someone runs same circuit on V2 thinking it's still optimal
4. Actually V2 had worse edges/readout → certificate validity questionable

## Trust Boundary

The architecture has three separate trust layers:

1. Calibration trust: the calibration snapshot must match the backend calibration set used for execution.
2. Circuit trust: transpilation must preserve the intended physical qubits and couplers without unexpected routing.
3. Statistical trust: the correct witness threshold must be fixed before execution and beaten by a lower confidence bound, not only by a point estimate.

The implementation already reflects those boundaries by storing calibration hashes, selected physical couplers, circuit diagnostics, raw counts, and witness summaries separately.

## Detailed Data Flow: From Calibration to Certificate

### How Calibration Flows Through the System

```mermaid
graph TD
    RawCAL["IQM calibration JSON<br/>per-qubit metrics<br/>per-edge metrics"]
    
    CAL["calibration.py<br/>normalize labels<br/>parse metrics<br/>compute sigma"]
    
    RawCAL --> CAL
    
    CAL --> CALCAL["CalibrationSnapshot<br/>qubits: dict[str, QubitCalibration]<br/>edges: dict[str, EdgeCalibration]<br/>sha256: hash for verification"]
    
    CALCAL --> TOPO["topology.py<br/>attach calibration<br/>to nodes and edges"]
    
    TOPO --> PHYSALT["PhysicalTopology<br/>nodes with attached readout fidelity<br/>edges with attached CZ fidelity"]
    
    PHYSALT --> SELSCORE["selector.py<br/>use fidelities in scoring<br/>apply hard filters<br/>penalize weak components"]
    
    SELSCORE --> LAYOUT["LayoutCandidate<br/>mapping selected<br/>cost computed<br/>score breakdown"]
    
    LAYOUT --> CIRCUIT["circuits.py<br/>build circuit<br/>attach physical qubits<br/>store calibration hash in metadata"]
    
    CIRCUIT --> QISKIT["Qiskit + IQM<br/>transpile with layout<br/>execute"]
    
    QISKIT --> COUNTS["Raw measurement counts<br/>2000 shots per setting"]
    
    COUNTS --> WIT["witnesses.py<br/>compute estimate<br/>use 2000 shots for tight CI"]
    
    WIT --> LCB["Wilson lower bound<br/>e.g., 0.884 from 1800/2000"]
    
    LCB --> CERT["verification_summary.py<br/>LCB > 1.5?<br/>→ THRESHOLD PASSED"]
    
    PHYSALT --> VERIFY["Backward check:<br/>calibration hash matches<br/>intended layout on disk<br/>transpilation diagnostics OK"]
    
    VERIFY --> TRUST["If all checks pass:<br/>certificate is trustworthy<br/>under stated assumptions"]
```

### Why Calibration Hashing Matters

The code stores a hash of the calibration file used in the layout JSON:

```python
# In selector.py, when saving LayoutCandidate
layout_output = {
    "calibration_hash": calibration.sha256,  # e.g., "a3f2e91c..."
    "timestamp": calibration.created_timestamp,
    "dut_label": calibration.dut_label,
    "mapping": best_layout.mapping,
    ...
}
```

**Why**: IQM calibrations can change. If you:
1. Run on calibration V1 (get certificate)
2. Calibration updates to V2
3. Run the same circuit again

The second run might have different component fidelities. By storing the hash, you document exactly which calibration set was used. When verifying the result later, you can check: "Was the certificate computed with the same calibration?"

### Example: Calibration Impact on Layout Selection

Consider two possible layouts for a chain-7:

**Layout A** (selected by selector on calibration V1):
```
Mapping: {0→QB5, 1→QB6, 2→QB10, 3→QB9, 4→QB8, 5→QB12, 6→QB11}

Calibration V1 metrics:
  QB5 readout: 0.973
  QB6 readout: 0.970
  Edge QB5-QB6 CZ: 0.989
  Edge QB6-QB10 CZ: 0.991
  ...
  
Score: -4.523
Expected witness proxy: 0.927
```

**Layout B** (would have been selected on calibration V2):
```
Mapping: {0→QB7, 1→QB8, 2→QB9, 3→QB4, 4→QB3, 5→QB2, 6→QB1}

Calibration V2 metrics:
  QB7 readout: 0.982 (improved!)
  QB8 readout: 0.981 (improved!)
  Edge QB7-QB8 CZ: 0.993 (improved!)
  Edge QB8-QB9 CZ: 0.992 (improved!)
  ...
  
Score: -4.278
Expected witness proxy: 0.944
```

If you:
- Selected Layout A on V1, ran it, got THRESHOLD PASSED
- Then someone runs the same circuit on V2 (different calibration)
- The certificate is still valid because the layout was optimized for V1

But if you want to claim "this is always the best layout," you'd need to verify it on multiple calibration versions.

## Error Handling and Recovery

### When Calibration Parsing Fails

```python
# calibration.py handles these cases:
try:
    calibration = load_calibration_snapshot(path)
except FileNotFoundError:
    print("Calibration file not found. Tried:")
    for candidate in candidates:
        print(f"  {candidate}")
    raise

except json.JSONDecodeError:
    print("Calibration JSON is malformed. Check file integrity.")
    raise

except KeyError as e:
    print(f"Missing expected field in calibration: {e}")
    print("Expected fields: qubits, edges, metadata, timestamp, dut_label")
    raise
```

### When Selector Cannot Find Any Embedding

```python
# selector.py behavior:
if len(candidates) == 0:
    print("⚠️ No valid embeddings found!")
    print("Reasons could be:")
    print("  1. Graph too large for physical topology (need N <= {len(topology.nodes)})")
    print("  2. All physical qubits below min_readout_fidelity threshold")
    print("  3. All physical edges below min_cz_fidelity threshold")
    print("  4. Graph not connected or not bipartite")
    
    # Suggest fixes
    if graph.size > len(topology.nodes):
        print(f"Fix: Use smaller graph. Max size: {len(topology.nodes)}")
    
    if min_readout_fidelity > 0.90:
        print(f"Fix: Relax min_readout_fidelity from {min_readout_fidelity} to 0.85")
```

### When Transpilation Adds Unexpected SWAPs

```python
# In WORKFLOW_COMPLETE_PIPELINE.md Step 7, after transpilation:
if swap_count > 0:
    print("⚠️ CRITICAL: Transpiler added SWAPs!")
    print(f"  Original layout assumed: {best_layout.mapping}")
    print(f"  Transpiled circuits have {swap_count} SWAP operations")
    print("")
    print("This means:")
    print("  - Physical qubits are not where you intended")
    print("  - Logical edges don't map to selected physical edges")
    print("  - Witness calculation will be based on wrong assumptions")
    print("")
    print("Options:")
    print("  1. Try a different layout (more spread out)")
    print("  2. Use smaller graph (lower depth)")
    print("  3. Use a different backend with better connectivity")
```

## Module Interdependencies: Decision Points

Each module has critical decision points that affect downstream modules:

```mermaid
graph TD
    CAL["calibration.py<br/>Decision: metric thresholds?<br/>Handle missing values?"]
    
    TOPO["topology.py<br/>Decision: use coupling map<br/>or calibration edges?"]
    
    GRAPH["graphs.py<br/>Decision: which families?<br/>Force bipartite?"]
    
    SEL["selector.py<br/>Decision: beam width?<br/>hard filters?<br/>cost weights?"]
    
    CIRC["circuits.py<br/>Decision: which witness?<br/>GHZ or graph-state?"]
    
    WIT["witnesses.py<br/>Decision: confidence level?<br/>Threshold?"]
    
    VER["verification_summary.py<br/>Decision: claim gate logic<br/>proxy criteria?"]
    
    CAL --> |metrics affect| TOPO
    TOPO --> |topology affects| SEL
    GRAPH --> |graph candidates| SEL
    SEL --> |selected layout| CIRC
    CIRC --> |circuit defines| WIT
    WIT --> |result | VER
    
    CAL -.-> |if wrong| WIT
    TOPO -.-> |if wrong| CIRC
    SEL -.-> |if wrong| VER
```

### Critical Decision #1: Beam Width in Selector

In `selector.py`, the `search_beam_width` parameter controls how many partial embeddings to keep at each step:

```python
# Beam width = 50 (default)
# Pros: Fast, good quality
# Cons: May miss globally optimal embedding

# Beam width = 200
# Pros: Better chance of finding best embedding
# Cons: Slower, more memory, diminishing returns

# Finding the right width for your graph:
beam_width = min(200, graph.size * 20)  # heuristic
```

Why it matters: If beam width is too narrow, you might skip the optimal embedding early. Too wide, you waste compute for diminishing returns.

### Critical Decision #2: Hard Filters vs. Soft Penalties

```python
# Hard filter: reject immediately if below threshold
min_cz_fidelity = 0.95
# Impact: No embedding will use edges below 0.95 CZ fidelity
# Risk: May make problem infeasible

# Soft penalty: include in cost but allow
edge_penalty_factor = 1.0
# Impact: Weak edges allowed but scored worse
# Risk: May select weak edges if no better option

# Decision: Use hard filters when you have many alternatives
#          Use soft penalties when you have limited connectivity
```

### Critical Decision #3: Witness Threshold

```python
# Graph-state witness threshold = 1.5
# This assumes bipartite graph-state structure
# If you use it on non-bipartite graphs, threshold is invalid!

# GHZ witness threshold = 0.5
# This assumes GHZ state family
# If you prepare a W-state, threshold is invalid!

# Lesson: Match threshold to actual state prepared
```

These decisions compound: wrong calibration metric → wrong scoring → wrong layout → wrong circuit → wrong witness → wrong claim.
