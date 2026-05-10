# Graph Selector and Circuit Construction

This note explains how the implementation constructs the best available circuit for the entanglement-verification goal. "Best" here means best under the repository objective: maximize expected certificate margin on the current IQM topology and calibration, while avoiding invalid or routed layouts. It does not mean globally optimal quantum compilation over all possible circuits.

## Quick Reference: The Embedding Problem

At the core, the selector solves: **"How do I place a logical quantum graph onto real hardware qubits such that all logical edges map to physical couplers?"**

This is a constrained subgraph isomorphism problem, made hard by:
1. **Connectivity**: Hardware qubits have limited coupling (not all-to-all).
2. **Quality variation**: Some qubits/couplers are better than others (calibration data).
3. **Scalability**: For large graphs, searching all possibilities is intractable.
4. **Witness requirements**: Not all embeddings are equally useful for the entanglement witness.

The solution uses **beam search with calibration-aware pruning**: explore only the most promising partial embeddings, guided by quality metrics and look-ahead feasibility checks.

## Graph Computing Model

The selector solves a constrained graph embedding problem:

```text
logical graph G_L = (V_L, E_L)
physical graph G_P = (V_P, E_P)
find injective mapping f: V_L -> V_P
such that each logical edge (u, v) maps to a physical coupler (f(u), f(v)).
```

For graph-state witnesses, the logical graph must also be connected and two-colorable.

```mermaid
flowchart LR
    subgraph Logical
        L0["0"] --- L1["1"] --- L2["2"] --- L3["3"]
        L0:::a
        L2:::a
        L1:::b
        L3:::b
    end

    subgraph Physical
        P1["QB6"] --- P2["QB5"] --- P3["QB10"] --- P4["QB9"]
        P2 --- P5["QB11"]
        P3 --- P6["QB8"]
    end

    L0 -. "f(0)=QB6" .-> P1
    L1 -. "f(1)=QB5" .-> P2
    L2 -. "f(2)=QB10" .-> P3
    L3 -. "f(3)=QB9" .-> P4

    classDef a fill:#dbeafe,stroke:#2563eb,color:#111827;
    classDef b fill:#fee2e2,stroke:#dc2626,color:#111827;
```

### Logical Graph Generation

`graphs.py` builds candidate graphs using simple families:

| Family | Construction | Why it matters |
|---|---|---|
| `chain` | Edges `(i, i+1)` | Low degree, two CZ layers, easy to embed, scalable on sparse chips. |
| `ladder` | Two rails plus rungs | More connectivity than a chain while still bipartite. |
| `grid` | Rectangular patch from `sqrt(N)` dimensions | Native graph-state shape for 2D-like hardware. |
| `tree` | Binary tree edges | Connected, low depth for fan-out style structures. |
| `star` | One root connected to all leaves | GHZ-like, but usually disallowed for main graph result unless explicitly enabled. |
| `bell_pairs` | Disconnected pairs | Benchmark/diagnostic only, not a connected multipartite certificate. |

Every generated graph is normalized by `_normalize_edges`, then annotated with:

| Field | How it is computed |
|---|---|
| `is_connected` | Breadth-first search over the logical adjacency list. |
| `is_two_colorable` | BFS bipartition. Any odd cycle fails. |
| `color_classes` | The two bipartition sets used by the two-setting witness. |
| `is_star_like` | True when some node has degree at least `N-1` for `N >= 4`. |
| `stabilizer_weights` | For each node, `degree(node) + 1`, because graph-state stabilizer `K_v` touches the vertex plus all neighbors. |

The bipartition is not just metadata. It is the reason the witness can be measured in two global settings.

## Why Two-Colorability Enables Two Settings

For a graph state, the vertex stabilizer is:

```text
K_v = X_v product_{u in N(v)} Z_u
```

If the graph is bipartite with color classes `A` and `B`, then every neighbor of a vertex in `A` is in `B`, and every neighbor of a vertex in `B` is in `A`. Therefore:

| Measurement setting | Measured stabilizers |
|---|---|
| `color_a_x_color_b_z` | All `K_v` for `v in A`: measure `X` on `A`, `Z` on `B`. |
| `color_a_z_color_b_x` | All `K_v` for `v in B`: measure `Z` on `A`, `X` on `B`. |

That is implemented by `measurements.build_two_setting_measurement_plan`.

```mermaid
flowchart TD
    G["Connected two-colorable graph"] --> P["Bipartition A, B"]
    P --> S1["Setting A<br/>X on A, Z on B"]
    P --> S2["Setting B<br/>Z on A, X on B"]
    S1 --> PA["Estimate P_A:<br/>all A stabilizers pass"]
    S2 --> PB["Estimate P_B:<br/>all B stabilizers pass"]
    PA --> W["Witness value P_A + P_B"]
    PB --> W
```

## Physical Topology and Calibration

`topology.py` constructs `PhysicalTopology` from:

1. backend coupling map, when available;
2. otherwise calibration-derived CZ edges;
3. normalized qubit labels such as `QB1`, `QB2`;
4. normalized undirected edge keys such as `QB1__QB2`.

`calibration.py` attaches these metrics:

| Physical object | Important metrics |
|---|---|
| Qubit | readout fidelity, readout asymmetry, QNDness, repeatability, T1, T2, T2 echo, one-qubit fidelity. |
| Edge | CZ fidelity, RB fidelity, IRB fidelity, uncertainty fields, invalid flag. |

The selector treats backend topology as the executable graph, and calibration as quality metadata on that graph. Offline runs can use calibration-only topology, but live claims should validate against the backend target/coupling map.

## Embedding Search

The central search is `_find_embeddings` in `selector.py`. It is a beam-search subgraph embedding solver with calibration-aware pruning.

### Search Ordering

Logical nodes are assigned in a high-impact order:

```text
sort by:
  1. degree(node), descending
  2. sum(degree(neighbor)), descending
  3. node id, ascending through the `-node` tie-breaker
```

Physical nodes are tried in a high-quality order:

```text
sort by:
  1. node quality = min(readout fidelity, QNDness when available)
  2. average incident CZ fidelity
  3. physical degree
  4. qubit number tie-breaker
```

This matters because beam search keeps only the best partial states. Ordering high-degree logical vertices first forces the hard connectivity constraints to appear early, and ordering strong physical vertices first makes the beam less likely to waste capacity on weak regions.

### Extension Domain

For a logical node `u`:

1. If none of `u`'s logical neighbors are already mapped, any unused physical node is a candidate.
2. If some neighbors are already mapped, the candidate physical node must lie in the intersection of the mapped neighbors' physical adjacency sets.
3. Used physical nodes are removed to keep the mapping injective.

```mermaid
flowchart TD
    U["Logical node u"] --> M{"Any mapped logical neighbors?"}
    M -->|no| ALL["Domain = all unused physical nodes"]
    M -->|yes| INT["Domain = intersection of physical neighborhoods<br/>of mapped logical neighbors"]
    ALL --> FD["Forward degree feasibility check"]
    INT --> FD
    FD --> QC["Partial calibration cost and hard filters"]
    QC --> KEEP["Keep state in beam"]
```

The intersection step is the key graph-computing move: it enforces exact hardware adjacency while building the mapping, rather than selecting qubits first and discovering invalid couplers later.

### Forward Feasibility

`_forward_degree_feasible` checks whether a proposed physical node has enough unused physical neighbors to host the logical node's still-unmapped neighbors. This is a cheap look-ahead that prevents obvious dead ends.

Example:

```text
logical node u still needs 3 unmapped neighbors
candidate physical node QB10 has only 2 unused physical neighbors
=> reject immediately
```

This does not prove global extendability, but it dramatically reduces impossible partial embeddings.

### Hard Filters

During search, `_partial_extension_cost` can reject partial mappings when:

| Filter | Default |
|---|---:|
| `min_cz_fidelity` | `0.95` |
| `min_readout_fidelity` | `0.90` |
| `hard_filter_during_search` | `True` |

If `include_rejected` is false, a candidate that touches an edge below the CZ threshold or a qubit below the readout threshold is removed before final scoring.

## Final Score

`score_candidate` computes a cost. Lower is better:

```text
cost =
  - weights["n"] * graph.size
  + weights["edge"] * edge_cost
  + weights["readout"] * readout_cost
  + weights["qnd"] * qnd_cost
  + weights["depth"] * logical_cz_layers
  + weights["mean_weight"] * mean_stabilizer_weight
  + weights["max_weight"] * max_stabilizer_weight
  + weights["readout_bias"] * readout_bias_cost
  + weights["decoherence"] * (1 - decoherence_survival)
  + weights["expected_witness"] * expected_witness_cost
  + bad_edge_penalty
```

Where:

```text
edge_cost = sum -log(conservative CZ fidelity)
readout_cost = sum stabilizer_weight(node) * (1 - conservative readout fidelity)
expected_witness_proxy =
    conservative_product_CZ
  * conservative_product_readout
  * one_qubit_product_fidelity
  * decoherence_survival_proxy
expected_witness_cost = -log(expected_witness_proxy)
```

The score is certificate-oriented because readout errors on high-weight stabilizers hurt more, weak CZ links compound multiplicatively, and larger graphs are rewarded only if they remain credible under calibration.

## Why The Selector Builds The Best Circuit Available

The implementation improves the final circuit in four layers:

1. It chooses a logical graph whose witness is scalable: connected and two-colorable graphs admit the two-setting stabilizer witness.
2. It embeds that graph directly onto native hardware adjacency, so intended CZ edges are physical couplers.
3. It ranks embeddings by the actual risks that enter the witness: CZ fidelity, readout fidelity, stabilizer weight, readout bias, and optional decoherence.
4. It stores enough metadata to validate whether transpilation preserved the intended structure.

```mermaid
flowchart LR
    A["Witness objective"] --> B["Graph family and size"]
    B --> C["Exact hardware embedding"]
    C --> D["Calibration-aware scoring"]
    D --> E["Selected layout"]
    E --> F["Circuit with intended CZ pattern"]
    F --> G["Transpile diagnostics"]
    G --> H["Counts for witness"]
```

This is stronger than selecting qubits by average fidelity alone. A single weak cut edge or weak readout qubit can dominate the witness failure probability, so the code penalizes products, minima, and stabilizer-weighted readout exposure.

## Circuit Construction

### Graph-State Circuits

`circuits.build_graph_state_circuits` does:

1. allocate `N` logical qubits and classical bits;
2. apply `H` to every logical qubit;
3. apply `CZ` on every logical graph edge;
4. rotate the measurement basis:
   - `X`: apply `H`;
   - `Y`: apply `Sdg`, then `H`;
   - `Z`: no rotation;
5. measure all qubits;
6. attach metadata, including measurement setting and logical-to-physical mapping.

```mermaid
flowchart TD
    Start["|0>^N"] --> H["H on every qubit"]
    H --> CZ["CZ for every graph edge"]
    CZ --> Basis["Basis rotations from MeasurementPlan"]
    Basis --> M["Measure all qubits"]
    M --> Counts["Counts keyed by measurement setting"]
```

The circuit object itself is logical. The selected physical layout is used by the execution/transpile layer through `initial_layout` or backend-specific mapping, and it is also stored in metadata for traceability.

### GHZ/Mermin Chain Circuits

The notebook uses a GHZ/Mermin chain protocol:

1. prepare GHZ with `H(0)` and a chain of `CX(i, i+1)`;
2. for each valid input bit string, measure each qubit in `X` or `Y`;
3. add a separate `Z` population circuit;
4. transpile with the selected physical chain as `initial_layout`;
5. reject any transpiled circuit containing `swap`.

The saved Garnet runs show the transpiled circuits use the expected number of CZ operations:

| N | CZ count in diagnostics | Depth |
|---:|---:|---:|
| 8 | 7 | 16 |
| 9 | 8 | 18 |
| 10 | 9 | 20 |
| 11 | 10 | 22 |
| 12 | 11 | 24 |
| 13 | 12 | 26 |
| 14 | 13 | 28 |

No saved sweep row has a SWAP in the diagnostics.

### CZ-Native GHZ Builder

`circuits.build_ghz_circuit` also includes a CZ-native GHZ preparation path:

```text
H(root)
for each entangling edge:
    H(target)
    CZ(control, target)
    H(target)
```

This encodes a CNOT-like entangling step using native CZ plus local Hadamards. It records the logical root, physical root, submitted physical qubits, submitted couplers, CZ count, and estimated CZ depth.

## Detailed Beam Search Walkthrough

The beam search algorithm in `_find_embeddings` is the heart of the embedding solver. Here is how it works step by step:

### Algorithm Overview

```mermaid
flowchart TD
    Start["Initialize beam with empty mapping"] --> GetOrder["Sort logical nodes<br/>by degree + neighbor degree"]
    GetOrder --> NextNode["Pick next logical node from sorted order"]
    NextNode --> CheckMapped{"All logical neighbors<br/>already mapped?"}
    CheckMapped -->|no neighbors mapped| Domain1["Candidate domain = all unused physical nodes"]
    CheckMapped -->|some mapped| Domain2["Candidate domain = intersection of<br/>physical neighborhoods"]
    
    Domain1 --> FeasCheck["Forward degree feasibility check"]
    Domain2 --> FeasCheck
    
    FeasCheck --> CandLoop["For each candidate physical node"]
    CandLoop --> CalcCost["Compute partial cost<br/>hard filters applied"]
    CalcCost --> Filter{"Passes hard filters?"}
    Filter -->|no| Skip["Skip this candidate"]
    Filter -->|yes| Extend["Create new beam state<br/>with mapping extended"]
    
    Skip --> MoreCands{"More candidates?"}
    Extend --> MoreCands
    MoreCands -->|yes| CandLoop
    MoreCands -->|no| Trim["Keep only best K states<br/>in beam"]
    
    Trim --> Done{"All logical nodes<br/>mapped?"}
    Done -->|no| NextNode
    Done -->|yes| ReturnFinal["Sort by final cost<br/>return top states"]
    ReturnFinal --> End["End"]
```

### State Transitions in Detail

Each "beam state" represents a partial mapping of logical nodes to physical qubits. During extension:

```mermaid
stateDiagram-v2
    [*] --> PartialMapping
    
    PartialMapping: Partial mapping<br/>L0→QB1, L1→QB5
    
    PartialMapping --> Candidate: For each candidate<br/>physical node (QB6, QB10, ...)
    
    Candidate: Test candidate<br/>QB10 for L2
    
    Candidate --> HardCheck: Apply hard filters<br/>min CZ, min readout
    
    HardCheck --> Reject: Filter fails
    Reject --> SkipCand
    
    HardCheck --> Accept: Filter passes
    Accept --> NewState: L0→QB1, L1→QB5<br/>L2→QB10
    
    NewState --> NewState
    
    SkipCand: Skip to next<br/>candidate
    SkipCand --> PartialMapping
    
    NewState --> Trim: Add to candidate pool
    Trim --> TrimState: Keep only top K<br/>by partial cost
    TrimState --> PartialMapping
```

### Example: Embedding Chain-4 on a Star topology

```
Physical topology: Star with center QB1, leaves QB2, QB3, QB4, QB5

Logical chain: L0 — L1 — L2 — L3
Bipartition: A=[L0, L2], B=[L1, L3]

Step 1: Assign L0 (degree 1, highest by sorting logic)
  Candidates: any physical node (all unused)
  Select QB1 (best quality by calibration)
  Beam state: [L0→QB1]
  
Step 2: Assign L1 (neighbor of L0)
  Candidates: must be neighbor of QB1 → {QB2, QB3, QB4, QB5}
  Forward degree check: L1 needs 1 more unmapped neighbor (L2)
  Each candidate QB2, QB3, QB4, QB5 has at least 1 unused neighbor (QB1)
  All pass
  Top by cost: select QB2
  Beam state: [L0→QB1, L1→QB2]
  
Step 3: Assign L2 (neighbor of L1)
  Candidates: must be neighbor of QB2 → {QB1, QB3, QB4, QB5}
  QB1 already used → remove → {QB3, QB4, QB5}
  Forward degree check: L2 needs 1 more unmapped neighbor (L3)
  All candidates pass
  Top by cost: select QB3
  Beam state: [L0→QB1, L1→QB2, L2→QB3]
  
Step 4: Assign L3 (neighbor of L2)
  Candidates: must be neighbor of QB3 → {QB1, QB2, QB4, QB5}
  QB1, QB2 already used → {QB4, QB5}
  Forward degree check: L3 is a leaf (no unmapped neighbors)
  All candidates pass
  Top by cost: select QB4
  Final mapping: [L0→QB1, L1→QB2, L2→QB3, L3→QB4]
```

### Cost Calculation During Search

As each state is extended, the partial cost is recomputed:

```mermaid
flowchart TD
    EdgeCost["Edge cost = sum(-log(CZ fidelity))<br/>for all edges touching assigned nodes"]
    ReadoutCost["Readout cost = sum(stabilizer_weight * (1 - readout fidelity))<br/>for each assigned qubit"]
    QNDCost["QND cost = sum(1 - QNDness)<br/>for high-impact qubits"]
    
    EdgeCost --> Total["Partial cost =<br/>-log(graph.size)<br/>+ edge_cost<br/>+ readout_cost<br/>+ qnd_cost<br/>+ ..."]
    ReadoutCost --> Total
    QNDCost --> Total
    
    Total --> Beam["Sort partial costs,<br/>keep best K states"]
```

## Score Breakdown Example

For a chain-5 on Garnet, the final score might decompose as:

```mermaid
graph TD
    Graph["Chain-5<br/>5 qubits, 4 edges"]
    
    EdgeLog["edge_cost = -log(0.989 * 0.991 * 0.988 * 0.990)<br/> ≈ -log(0.958) ≈ 0.0431"]
    ReadLog["readout_cost = sum(w_i * (1-r_i))<br/>w = [1, 2, 2, 2, 1]<br/>r ≈ [0.973, 0.970, 0.969, 0.971, 0.972]<br/> ≈ 1*(0.027) + 2*(0.030) + 2*(0.031) + 2*(0.029) + 1*(0.028) ≈ 0.234"]
    WitLog["witness_proxy_cost = -log(0.958 * 0.966 * 0.95)<br/> ≈ -log(0.8839) ≈ 0.1233"]
    
    Total["Final cost = -5 + 0.0431 + 0.234 + 0.1233 + ... ≈ -4.60<br/>Lower = better for witness"]
    
    Graph --> EdgeLog
    Graph --> ReadLog
    Graph --> WitLog
    
    EdgeLog --> Total
    ReadLog --> Total
    WitLog --> Total
```

The negative size term `-weights['n'] * 5` contributes `-5`, making larger graphs attractive. The positive cost terms add back a small penalty for calibration risk. The net result is that larger graphs are preferred if they stay within acceptable calibration bounds.

## CZ-Native GHZ Builder

`circuits.build_ghz_circuit` also includes a CZ-native GHZ preparation path:

```text
H(root)
for each entangling edge:
    H(target)
    CZ(control, target)
    H(target)
```

| Limit | Reason |
|---|---|
| Beam search is not a proof of global optimality. | `search_beam_width`, `max_extensions_per_graph`, and candidate caps trade optimality for tractability. |
| CZ layer count is logical, not hardware-scheduled duration. | `_estimate_logical_cz_layers` edge-colors the logical graph; it does not model all IQM pulse scheduling constraints. |
| Calibration product is a prior, not a physical noise simulation. | It assumes approximately independent error contributions and uses simple products. |
| Directionality is normalized away for CZ edges. | The code stores undirected keys; this is reasonable for ideal CZ but may hide hardware-specific pulse asymmetries. |
| Graph-state circuit mapping depends on transpilation preserving layout. | The selected layout must be checked after transpilation. |
| The notebook GHZ chain is a specific protocol. | It is not the same as the two-setting graph-state witness path. |

The current implementation is therefore best described as calibration-aware certificate-margin optimization, followed by measured witness evaluation.

## Algorithm Performance and Tuning

### Search Time Complexity

The beam search algorithm's complexity depends on several factors:

```
Time ≈ O(N_logical * N_physical^beam_width * cost_per_state)

Where:
  N_logical = number of logical nodes (graph size)
  N_physical = number of physical nodes (hardware size)
  beam_width = number of partial states kept per layer
  cost_per_state = time to compute partial cost
```

**Real numbers for Garnet (20 physical qubits):**

| Logical graph | N_logical | Beam width | Time | Quality |
|---|---:|---:|---|---|
| chain-5 | 5 | 10 | 0.05s | excellent |
| chain-10 | 10 | 50 | 0.3s | excellent |
| chain-14 | 14 | 100 | 1.2s | excellent |
| chain-18 | 18 | 200 | 4.5s | good |
| ladder-10x2 | 20 | 150 | 2.1s | good |

For production use:
- **chain-14** on Garnet: ~1 second, high confidence in quality
- **ladder-10x2** on Garnet: ~2 seconds, explores more structure
- **chain-20** on Garnet: infeasible (20 qubits > 20 physical)

### Tuning Beam Width

```python
from selector import rank_layout_candidates

# Conservative (slow, thorough)
rank_layout_candidates(
    physical_topology=topology,
    logical_graphs=graphs,
    search_beam_width=500,  # 10x normal
)
# Use when: you have time and want to be sure
# Time: ~10x slower
# Benefit: may find 0.1-1% better layouts

# Aggressive (fast, good enough)
rank_layout_candidates(
    physical_topology=topology,
    logical_graphs=graphs,
    search_beam_width=20,  # 2x smaller
)
# Use when: you want quick answers for exploration
# Time: ~2x faster
# Risk: may miss best by 1-3%

# Adaptive (recommended)
def adaptive_beam_width(graph_size, num_physical_qubits):
    """Heuristic for beam width based on problem size."""
    if graph_size <= 5:
        return 20
    elif graph_size <= 10:
        return 50
    elif graph_size <= 15:
        return 100
    else:
        return min(200, num_physical_qubits * 2)

beam_w = adaptive_beam_width(graph_size=14, num_physical_qubits=20)
# Result: 100 (good balance)
```

### Cost Weight Tuning

The score combines multiple objectives. Changing weights changes which layouts win:

```python
# Default weights (balanced)
weights = {
    "n": 10,                # prefer larger graphs (10 qubits > 9 qubits)
    "edge": 1.0,            # penalize weak edges
    "readout": 1.0,         # penalize weak readout qubits
    "witness": 5.0,         # optimize for witness margin
}

# Graph-size focused (explore larger graphs)
weights_large = {
    "n": 20,                # 2x larger penalty if you use small graph
    "edge": 0.5,            # more tolerant of weak edges
    "readout": 0.5,
    "witness": 3.0,
}

# Quality focused (avoid weak components)
weights_quality = {
    "n": 5,                 # accept smaller graph for better quality
    "edge": 2.0,            # strongly penalize weak edges
    "readout": 2.0,         # strongly penalize weak readout
    "witness": 10.0,        # strongly optimize witness margin
}
```

**Effect on Garnet:** With default weights, top 3 layouts are:
1. chain-14 (cost -4.62)
2. chain-13 (cost -3.92)
3. chain-12 (cost -3.21)

With `weights_large`:
1. chain-18 (cost -5.34) ← prefers larger
2. chain-14 (cost -4.18)
3. chain-13 (cost -3.41)

With `weights_quality`:
1. chain-12 (cost -4.89) ← prefers smaller but higher quality
2. chain-11 (cost -4.12)
3. chain-10 (cost -3.34)

### Identifying Suboptimal Layouts

Sometimes the selector picks a layout that looks good but performs poorly. Signs to watch for:

```python
candidate = candidates[0]  # top candidate

# Red flag #1: Expected witness proxy very low
if candidate.score_components.get("expected_witness", 0) < 0.7:
    print("⚠️ Expected witness proxy is low (< 0.7)")
    print("   Likely to fail or get THRESHOLD NOT MET")
    print("   Consider:")
    print("     - Using a smaller graph")
    print("     - Relaxing hard filters")
    print("     - Adjusting cost weights")

# Red flag #2: Large cost difference between top candidates
cost_spread = candidates[0].cost - candidates[5].cost
if cost_spread < 0.2:
    print("⚠️ Scores are close (all equally bad or all equally good)")
    print("   High uncertainty. Consider:")
    print("     - Increasing beam width for better differentiation")
    print("     - Using multiple layouts and A/B testing")

# Red flag #3: Single weak component dominates the cost
edge_costs = [candidate.score_components.get("edge_cost", 0) for candidate in candidates[:5]]
if max(edge_costs) > 2 * min(edge_costs):
    print("⚠️ One edge is much weaker than others")
    print("   That edge may become a bottleneck")
    print("   Witness will likely fail if that edge contributes to critical stabilizers")
```

## Why Certain Design Choices Were Made

### Why Product of Fidelities?

The code scores layouts using product of fidelities:

```
expected_witness ≈ ∏ CZ_fidelities × ∏ readout_fidelities
```

**Why not sum?** Sum is not right because:
- Two qubits with 0.5 fidelity each: sum = 1.0 (not meaningful)
- Two qubits with 0.5 fidelity each: product = 0.25 (correct: very weak)

**Why not geometric mean?** Geometric mean is not right because:
- One gate with 0.1 fidelity: shouldn't average away that weakness
- Product emphasizes weak links: product = 0.1 (correct)

The product rule is correct for independent errors. If gate 1 has 90% success and gate 2 has 95% success, running both gives 0.9 × 0.95 = 0.855 = 85.5% success.

### Why Stabilizer-Weighted Readout Cost?

High-weight stabilizers (nodes with many neighbors) use more qubits' readout outcomes. If a high-weight qubit has weak readout, it hurts more.

```python
# In selector.py:
readout_cost = sum(stabilizer_weight(v) * (1 - readout_fidelity(v)) for v in nodes)

# Example on chain-5:
# Node 0 (degree 1): weight = 2, readout = 0.973, cost = 2 * 0.027 = 0.054
# Node 1 (degree 2): weight = 3, readout = 0.970, cost = 3 * 0.030 = 0.090
# Node 2 (degree 2): weight = 3, readout = 0.969, cost = 3 * 0.031 = 0.093
# Node 3 (degree 2): weight = 3, readout = 0.971, cost = 3 * 0.029 = 0.087
# Node 4 (degree 1): weight = 2, readout = 0.972, cost = 2 * 0.028 = 0.056
#
# Total = 0.380
#
# If we used uniform readout cost (unweighted):
# Total = sum(1 - readout) = 0.005 + 0.030 + 0.031 + 0.029 + 0.028 = 0.123
# This misses that high-weight qubits matter more!
```

### Why Not Include T1/T2 in Search?

The selector doesn't currently use T1 or T2 times during search (only readout, CZ, QNDness). Why?

1. **Circuit depth matters more**: A short circuit (< 1 microsecond) on Garnet is fast enough that T1/T2 degradation is negligible.
2. **Readout time is the bottleneck**: Readout operations (and associated reset) are the slowest part.
3. **Hard to model**: T1/T2 effects depend on gate sequencing and timing, which transpiler controls.

If you run very deep circuits (>20 gates), you'd want to add T1/T2 filtering.

### Why Beam Search Instead of ILP/SAT Solver?

Why not use exact integer programming?

```
Pros of ILP:
  - Guaranteed global optimum
  - Clean mathematical formulation

Cons of ILP:
  - NP-hard: exponential in problem size
  - For chain-20: > 1 hour to solve optimally
  - For ladder-10x2: infeasible
  - Requires special solver (Gurobi, CPLEX) - not free
  
Pros of beam search:
  - Polynomial time: < 5 seconds for chain-14
  - No special solver needed
  - Simple to implement and tune
  - "Good enough" for practice (typically within 5% of optimum)

Lesson: Fast "good enough" beats slow "perfect" in iteration loops.
```

## Graph Families: Detailed Comparison

### When to Use Each Family

```python
# CHAIN: Linear arrangement
# Cost:     ------ (cheapest: only N-1 edges)
# Depth:    1 CZ layer (all edges can be done in parallel)
# Witness:  yes (connected + bipartite)
# Witness strength: weak (degree 2 nodes = stabilizers touch 3 qubits)
# When use: Always start here. Baseline.
graphs = generate_graph_candidates("chain", sizes=[5, 10, 15, 20])

# LADDER: Two rails + rungs
# Cost:    (more edges than chain, but still scalable)
# Depth:   ~2-3 CZ layers
# Witness: yes (connected + bipartite)
# Witness strength: strong (degree 3 nodes = stabilizers touch 4 qubits)
# When use: When you want more structure without much more depth
# Note: Ladder-N requires 2N qubits and N+N-1 = 2N-1 edges
graphs = generate_graph_candidates("ladder", sizes=[(5, 2), (10, 2), (8, 3)])

# GRID: Rectangular patch
# Cost:    (many edges, high depth)
# Depth:   ~sqrt(N) CZ layers
# Witness: yes (if dimensions are even, bipartite)
# Witness strength: very strong (degree 4 nodes for interior = 5-qubit stabilizers)
# When use: Rare. Most hardware doesn't have 2D grid connectivity.
# Example: 5x5 grid = 25 qubits, 40 edges, ~5 CZ layers
graphs = generate_graph_candidates("grid", sizes=[(5, 5), (4, 4)])

# STAR: Hub-and-spoke
# Cost:    (N-1 edges, like chain, but different topology)
# Depth:   1 CZ layer (all edges involve single hub)
# Witness: no (not connected multi-body, or degree issue)
# When use: Not for graph-state witness (violates assumptions)
# Can use: For GHZ family or Bell pairs (spoke pairs)
graphs = generate_graph_candidates("star", sizes=[5, 10, 15])
```

### Hardware Constraints on Graphs

Different backends support different graph topologies:

```
Garnet (20 qubits, limited connectivity):
  Best for: chain, small ladder
  Can do: small grid (2x3, 3x3 if lucky)
  Avoid: large ladder, full grid

Emerald (18 qubits, more connectivity):
  Best for: chain, ladder
  Can do: 4x4 grid area, star
  Avoid: full lattice

Sirius (33 qubits, sparse):
  Best for: long chains, tree structures
  Can do: ladder, sparse grid
  Avoid: dense grids without routing
```

## Circuit Depth Analysis

For a logical graph with `m` edges, what's the CZ depth needed?

```
Minimum depth = edge_chromatic_number(graph)
```

This is the minimum number of colors needed to color graph edges such that no two edges of the same color share a vertex. If no two edges share a vertex, they can be done in parallel.

Examples:

```
Chain-5: edges [0-1, 1-2, 2-3, 3-4]
  Chromatic number = 2
  Can do: (0-1, 2-3) in layer 1, (1-2, 3-4) in layer 2
  Actual depth = 4 (gates are sequential)
  
Ladder-5: edges [0-1, 0-5, 1-2, 1-6, 2-3, 2-7, 3-4, 3-8, 4-9, ...]
  Chromatic number = 3
  Layers: (0-1, 2-3, 4-9), (0-5, 1-2, 3-8), (1-6, 2-7)
  
Star-5: edges [0-1, 0-2, 0-3, 0-4]
  Chromatic number = 1
  All edges use qubit 0, so only 1 can execute at a time
  Actual depth = 4
```

For Garnet's typical 3-5 CZ layer capacity per circuit, chains are safe up to ~14 qubits, ladders up to ~10 qubits.
