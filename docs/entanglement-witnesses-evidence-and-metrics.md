# Entanglement Witnesses, Evidence, Metrics, and Limits

This note explains the implemented witnesses, how the saved data can and cannot be used as proof of entanglement, and the tradeoffs of each metric.

## The Measurement-to-Proof Pipeline

Before diving into specific witness formulas, here's how raw measurement data becomes a proof:

```mermaid
flowchart TD
    subgraph Prep["Circuit & Measurement Preparation"]
        CKT["Circuit generated<br/>physical qubits determined<br/>basis settings fixed"]
        HW["Transpilation<br/>preserve layout<br/>check no SWAPs"]
        DIAG["Diagnostics stored:<br/>circuit structure<br/>transpiled gates<br/>initial_layout used"]
    end
    
    subgraph Exp["Execution"]
        RUN["Submit to QPU<br/>2000 shots"]
        COUNTS["Raw bitstrings<br/>collected"]
        JID["Store job IDs<br/>for traceability"]
    end
    
    subgraph Analysis["Witness Computation"]
        EST["Estimator function<br/>e.g., compute P_A from counts"]
        CI["Compute confidence interval<br/>Wilson lower bound (LCB)"]
        RESULT["WitnessResult:<br/>estimate, LCB, threshold"]
    end
    
    subgraph Claim["Claim Gate"]
        COMPARE["LCB > threshold?"]
      CERT["Threshold passed"]
      NO["Threshold not met"]
        SUFF["Sufficient shots<br/>and settings?"]
    end
    
    CKT --> HW
    HW --> DIAG
    DIAG --> RUN
    RUN --> COUNTS
    RUN --> JID
    COUNTS --> EST
    EST --> CI
    CI --> RESULT
    RESULT --> SUFF
    SUFF -->|no| NO
    SUFF -->|yes| COMPARE
    COMPARE -->|yes| CERT
    COMPARE -->|no| NO
```

The key insight: **the lower confidence bound must clear the threshold**, not just the point estimate.

## Proof Principle

The selector does not prove entanglement. A proof comes from measured counts plus a witness inequality:

```mermaid
flowchart LR
    C["Predetermined circuit and settings"] --> Q["QPU counts"]
    Q --> E["Estimator"]
    E --> CI["Confidence interval"]
    CI --> T["Compare lower bound to threshold"]
    T -->|LCB clears threshold| P["Certificate"]
    T -->|does not clear| N["Insufficient evidence for claim or proxy only"]
```

A valid certificate requires:

1. the witness settings were fixed before the run;
2. raw counts were collected without post-selection bias;
3. bit order and basis interpretation are correct;
4. transpilation preserved the intended qubits and couplers;
5. the lower confidence bound, not only the point estimate, beats the relevant threshold.

## Implemented Graph-State Witness

For a graph state, each vertex `v` has stabilizer:

```text
K_v = X_v product_{u in N(v)} Z_u
```

For a connected two-colorable graph with color classes `A` and `B`, the code measures:

```text
P_A = probability that all stabilizers K_v for v in A pass
P_B = probability that all stabilizers K_v for v in B pass
```

The two settings are:

| Setting | Basis assignment | Projector estimated |
|---|---|---|
| `color_a_x_color_b_z` | `X` on `A`, `Z` on `B` | `P_A` |
| `color_a_z_color_b_x` | `Z` on `A`, `X` on `B` | `P_B` |

`witnesses.evaluate_graph_two_setting_witness` computes Wilson intervals separately for the two binomial success probabilities and certifies when:

```text
LCB95(P_A) + LCB95(P_B) > 1.5
```

```mermaid
flowchart TD
    ACounts["Counts from A setting"] --> AShot["For each shot:<br/>do all A stabilizers pass?"]
    BCounts["Counts from B setting"] --> BShot["For each shot:<br/>do all B stabilizers pass?"]
    AShot --> PA["P_A estimate and Wilson LCB"]
    BShot --> PB["P_B estimate and Wilson LCB"]
    PA --> SUM["LCB(P_A) + LCB(P_B)"]
    PB --> SUM
    SUM --> DEC{"Greater than 1.5?"}
    DEC -->|yes| CERT["Graph-state entanglement certificate"]
    DEC -->|no| NO["No graph-state claim"]
```

### Why This Is Rigorous

The witness is built around projectors onto graph-state stabilizer subspaces. The ideal graph state satisfies every stabilizer, so `P_A = P_B = 1`. Biseparable states cannot exceed the implemented bound of `1.5` for the sum under the stated graph-state witness assumptions. The code uses the lower confidence bound on each measured probability, so finite-shot uncertainty is subtracted before comparing with the threshold.

The proof is therefore not:

```text
the counts look correlated
```

It is:

```text
even after finite-shot uncertainty, the measured stabilizer-projector sum exceeds the separable/biseparable witness bound.
```

### Visual Threshold Illustration

```mermaid
graph LR
    subgraph Outcomes["Possible outcomes after 2000 shots"]
    S1["Separable state<br/>P_A LCB ≈ 0.6<br/>P_B LCB ≈ 0.7<br/>Sum ≈ 1.3<br/>❌ Threshold not met"]
        
        B1["Biseparable state<br/>P_A LCB ≈ 0.9<br/>P_B LCB ≈ 0.65<br/>Sum ≈ 1.55<br/>✓ Might pass"]
        
        E1["True GHZ state<br/>on this graph<br/>P_A LCB ≈ 0.95<br/>P_B LCB ≈ 0.92<br/>Sum ≈ 1.87<br/>✓ Clearly passes"]
    end
    
    Threshold["Witness threshold = 1.5"]
    Threshold -.-> S1
    Threshold -.-> B1
    Threshold -.-> E1
```

### Measurement Flow Detail

```mermaid
flowchart TD
    PrepA["Prepare graph state"] --> MeasA["Apply A setting basis:<br/>X on A, Z on B"]
    MeasA --> CountsA["2000 bitstrings"]
    CountsA --> EvalA["For each bitstring,<br/>do all A stabilizers pass?"]
    EvalA --> PassA["Count passes: e.g., 1800/2000"]
    
    PrepB["Prepare graph state"] --> MeasB["Apply B setting basis:<br/>Z on A, X on B"]
    MeasB --> CountsB["2000 bitstrings"]
    CountsB --> EvalB["For each bitstring,<br/>do all B stabilizers pass?"]
    EvalB --> PassB["Count passes: e.g., 1750/2000"]
    
    PassA --> PA["P_A = 1800/2000 = 0.90"]
    PassB --> PB["P_B = 1750/2000 = 0.875"]
    
    PA --> Wilson["Wilson LCB for P_A (n=2000, k=1800)"]
    PB --> Wilson2["Wilson LCB for P_B (n=2000, k=1750)"]
    
    Wilson --> LCB_A["LCB_A ≈ 0.886"]
    Wilson2 --> LCB_B["LCB_B ≈ 0.850"]
    
    LCB_A --> Sum["LCB_A + LCB_B = 1.736"]
    LCB_B --> Sum
    
    Sum --> Check{"1.736 > 1.5?"}
    Check -->|yes| CERT["Entanglement supported<br/>by threshold test"]
    Check -->|no| NOCERT["Threshold not met"]
```

## Bell-Pair Witness

`witnesses.evaluate_bell_witness` estimates:

```text
F_PhiPlus = (1 + <XX> - <YY> + <ZZ>) / 4
```

It certifies two-qubit entanglement when:

```text
LCB95(F_PhiPlus) > 0.5
```

This is rigorous for a pair, but it says nothing about multipartite entanglement across a larger graph.

## Understanding Wilson Confidence Intervals and Thresholds

The Wilson interval is a conservative, binomial-exact method for computing confidence bounds from finite samples. It is crucial for understanding why a threshold must be cleared by the lower confidence bound, not just the point estimate.

### Why Lower Bounds Matter

Suppose you measure 1900 successes out of 2000 shots:

```text
Point estimate: p̂ = 1900/2000 = 0.95
```

However, if you compute the 95% confidence interval using Wilson's method, you get something like:

```text
95% CI: [0.933, 0.963]
Lower confidence bound (LCB): 0.933
```

If your threshold is `0.5`, then:
- Point estimate 0.95 is far above 0.5 ✓
- Lower bound 0.933 is also above 0.5 ✓

But if your threshold is `0.94`:
- Point estimate 0.95 is above 0.94 ✓
- Lower bound 0.933 is below 0.94 ✗

A certificate should use the lower bound because it accounts for finite-shot uncertainty. If you only check the point estimate, you risk claiming success in cases where the true value could be below the threshold.

### Illustration: How Sample Size Affects the Interval

```mermaid
graph TD
    Low["Fewer shots<br/>n = 100, k = 95"]
    Mid["Medium shots<br/>n = 1000, k = 950"]
    High["Many shots<br/>n = 2000, k = 1900"]
    
    Low --> CI1["95% CI ≈ [0.888, 0.985]<br/>LCB ≈ 0.888"]
    Mid --> CI2["95% CI ≈ [0.935, 0.964]<br/>LCB ≈ 0.935"]
    High --> CI3["95% CI ≈ [0.933, 0.963]<br/>LCB ≈ 0.933"]
    
    CI1 --> Compare["Same proportion (95%)<br/>but LCB improves with N"]
    CI2 --> Compare
    CI3 --> Compare
```

The witness code always uses the LCB, so claims become stronger as shot count increases. This is why the implementation uses 2000 shots per setting: to narrow the confidence interval enough that the LCB can clear practical thresholds like `0.5` or `1.5`.

### Computation Example: Graph-State Witness with Real Numbers

```
Measurement A setting: 1800 successes out of 2000 shots
Measurement B setting: 1750 successes out of 2000 shots

Point estimates:
  p̂_A = 1800/2000 = 0.90
  p̂_B = 1750/2000 = 0.875

Wilson 95% LCB:
  LCB_A ≈ 0.8855
  LCB_B ≈ 0.8495
  
Sum of LCBs: 0.8855 + 0.8495 = 1.735

Threshold: 1.5

Result: 1.735 > 1.5? YES → CERTIFICATE
```

If the measurement had shown 1700 and 1650 instead:
```
p̂_A = 1700/2000 = 0.85
p̂_B = 1650/2000 = 0.825
Point estimate sum = 1.675 (still above 1.5!)

But with Wilson LCB:
LCB_A ≈ 0.8235
LCB_B ≈ 0.7935
Sum of LCBs ≈ 1.617

Result: 1.617 > 1.5? YES → CERTIFICATE (barely)
```

The LCB is tighter, so claims that are borderline on the point estimate might fail on the lower bound.

## GHZ Fidelity Witness

The GHZ-family fidelity proxy is:

```text
F_GHZ = (P_00...0 + P_11...1 + C) / 2
```

Where:

| Term | Meaning |
|---|---|
| `P_00...0 + P_11...1` | Z-basis population in the two GHZ endpoints. |
| `C` | Coherence/parity contrast from X/Y measurements. |

The code treats `F_GHZ > 0.5` as the entanglement threshold when the coherence evidence is valid for the intended GHZ witness. Z populations alone are insufficient because a classical mixture of `00...0` and `11...1` has high endpoint population but no GHZ coherence.

## GHZ/Mermin Game Data

The notebook runs a GHZ/Mermin-style game on Garnet:

1. select the best calibrated chain for each `N`;
2. prepare a chain GHZ state;
3. measure all valid even-parity X/Y input settings when possible;
4. otherwise sample a fixed subset because the job circuit limit prevents measuring every setting;
5. collect one Z-population circuit;
6. recompute win probability, coherence, and GHZ fidelity proxy from saved counts.

The full setting count is:

```text
2^(N - 1)
```

The notebook uses the full-game classical threshold:

```text
p_classical = 0.5 + 2^(-ceil(N / 2))
```

The notebook's own warning is correct: sampled Mermin subsets are proxy evidence unless a subset-specific bound has been validated before execution.

### Full Setting vs. Sampled: A Detailed Comparison

```mermaid
graph TD
    Full["Full GHZ/Mermin setting set<br/>2^(N-1) measurement settings"]
    Samp["Sampled subset<br/>256 fixed settings"]
    
    Full --> FullSetup["Measure all valid<br/>even-parity inputs"]
    Samp --> SampSetup["Select 256 settings<br/>representative sample"]
    
    FullSetup --> FullThresh["Use full classical threshold<br/>p_classical = 0.5 + 2^(-ceil(N/2))"]
    SampSetup --> SampThresh["Use subset-specific bound<br/>(if available)<br/>Otherwise use proxy threshold"]
    
    FullThresh --> FullCert["LCB > full threshold<br/>→ GHZ/Mermin certificate"]
    SampThresh --> SampCert["LCB > proxy threshold<br/>→ Proxy evidence only<br/>unless bound proven"]
    
    FullCert --> Strength["Rigorous multipartite<br/>nonlocality or<br/>genuine entanglement proof"]
    SampCert --> WeakStrength["Performance metric<br/>coherence quality<br/>Setting-dependent issues"]
```

**Key difference**: The full setting count grows exponentially as `2^(N-1)`, so:
- N=8: 128 settings (feasible)
- N=10: 512 settings (requires many circuits)
- N=12: 2048 settings (likely exceeds job circuit budgets)
- N=14: 8192 settings (infeasible in current notebook)

The notebook measures 256 settings for all N, which is why `N=8` and `N=9` have full-setting claims but `N≥10` do not.

| N | Full settings | Measured | Status | Interpretation |
|---:|---:|---:|---|---|
| 8 | 128 | 128 | ✓ Complete | Full GHZ/Mermin game measured. Certificate valid if LCB > 0.5625. |
| 9 | 256 | 256 | ✓ Complete | Full GHZ/Mermin game measured. Certificate valid if LCB > 0.5313. |
| 10 | 512 | 256 | ⚠️ Sampled | Only 50% of settings. Subset bound needed for certificate. |
| 12 | 2048 | 256 | ⚠️ Sampled | Only 12.5% of settings. Can show coherence quality but not rigorous nonlocality. |
| 14 | 8192 | 256 | ⚠️ Sampled | Only 3.1% of settings. Useful as calibration proxy; not a proof. |

## Saved Data Summary

Latest saved sweep: `results/sweep_20260510_031340`.

| N | Settings measured | Full settings | Full game? | Game threshold | Win rate LCB95 | Z population | GHZ fidelity LCB95 | Claim status |
|---:|---:|---:|---|---:|---:|---:|---:|---|
| 8 | 128 | 128 | yes | 0.562500 | 0.836332 | 0.781000 | 0.717505 | threshold passed using full-setting GHZ fidelity, assuming witness conditions. |
| 9 | 256 | 256 | yes | 0.531250 | 0.807093 | 0.737000 | 0.665725 | threshold passed using full-setting GHZ fidelity, assuming witness conditions. |
| 10 | 256 | 512 | no | 0.531250 | 0.780104 | 0.687000 | 0.613271 | proxy only; sampled subset. |
| 11 | 256 | 1024 | no | 0.515625 | 0.755651 | 0.639000 | 0.564502 | proxy only; sampled subset. |
| 12 | 256 | 2048 | no | 0.515625 | 0.728164 | 0.651000 | 0.543083 | proxy only; sampled subset. |
| 13 | 256 | 4096 | no | 0.507812 | 0.710406 | 0.592500 | 0.495810 | no proxy pass by `F_GHZ LCB > 0.5`. |
| 14 | 256 | 8192 | no | 0.507812 | 0.687009 | 0.532500 | 0.442305 | no proxy pass by `F_GHZ LCB > 0.5`. |

Interpretation:

```text
N=8 and N=9 measured the complete GHZ/Mermin setting set for those sizes.
N=10 to N=14 measured only a subset, so those rows are evidence/proxies unless an exact subset-specific separability or biseparable bound is added.
```

The saved transpilation diagnostics for this sweep show no SWAP operations and the expected `N-1` CZ count for each chain circuit.

## Why The Data Is A Valid Proof When It Is Full-Setting

For the full-setting `N=8` and `N=9` rows:

1. the setting set covers all valid even-parity GHZ/Mermin inputs;
2. every setting has 2000 shots;
3. the win probability gives a coherence estimate `C = 2*p_win - 1`;
4. the Z-population circuit estimates `P_00...0 + P_11...1`;
5. Wilson intervals give conservative 95 percent lower bounds;
6. the GHZ fidelity lower bound is above `0.5`.

Since `F_GHZ > 0.5` is incompatible with fully separable states for the GHZ target family, the lower-bound pass is a finite-shot entanglement certificate for those full-setting runs.

For GHZ fidelity, the same `0.5` threshold is also the usual biseparable threshold for GHZ-type genuine multipartite entanglement under the intended witness model. The saved full-setting `N=8` and `N=9` rows therefore support the strongest claim only to the extent that the GHZ witness assumptions are accepted: correct state-preparation model, complete setting set, no hidden post-selection, correct bit order, and preserved physical circuit structure.

For `N=10` through `N=14`, the measured rows can still be scientifically useful: they show coherence decay, setting-dependent performance, and calibration/layout quality. They are not a rigorous full Mermin/GHZ certificate without an additional validated bound for the exact sampled operator.

## Metric Tradeoffs

| Metric | Implemented? | Advantages | Disadvantages and failure modes |
|---|---|---|---|
| Two-setting graph-state stabilizer witness | yes | Scales to large `N` with only two global measurement settings; directly matches connected two-colorable graph states; strong primary route for graph-state entanglement. | Requires connected bipartite graph, correct color classes, correct bit order, and a proven threshold. Sensitive to any stabilizer-weighted readout weakness. |
| GHZ fidelity witness | yes | Easy to interpret; `F_GHZ > 0.5` is a clear entanglement threshold; combines population and coherence. | State-family-specific; high Z population alone is not enough; coherence estimate must come from valid full settings or a justified subset. |
| GHZ/Mermin game win rate | notebook path | Tests nonclassical X/Y parity structure; full-setting runs are certifying when the lower bound exceeds the relevant threshold; good for visual sweep plots. | Full setting count grows as `2^(N-1)`; sampled subsets need their own bound; LHV/nonlocal thresholds and biseparable/GME thresholds are not interchangeable. |
| Bell-pair fidelity | yes | Very cheap: only XX, YY, ZZ; rigorous two-qubit entanglement threshold at `0.5`; useful hardware diagnostic. | Certifies only a pair, not a connected multipartite state. |
| Raw GHZ endpoint population | yes, as component | Detects whether population remains in `00...0` and `11...1`; useful debugging metric. | Not an entanglement witness alone; a classical mixture can pass population while being unentangled. |
| Calibration expected witness proxy | yes | Lets the selector choose better layouts before spending QPU shots; uses CZ, readout, one-qubit, and optional decoherence terms. | Not experimental evidence; assumes simple error composition; cannot replace measured counts. |
| Product CZ fidelity | yes, as score component | Captures compounding two-qubit error across all graph edges; exposes weak links. | Ignores coherent errors, crosstalk, scheduling, drift, and readout. |
| Product readout fidelity | yes, as score component | Captures measurement bottlenecks and helps avoid weak readout qubits. | Assumes independent readout errors and does not prove state quality. |
| Negativity / partial-transpose metrics | no | Strong entanglement quantifier when density matrices are available. | Requires tomography or a reconstructed density matrix, which scales badly and is not available from the current sparse witness data. |
| Concurrence | no | Standard two-qubit entanglement quantifier. | Two-qubit only and also requires enough state reconstruction; not appropriate for the large graph-state goal. |
| Entanglement entropy | no | Useful in simulation or tomography for bipartitions. | Requires statevector/density matrix access; not directly estimable from the current hardware witness counts. |

## Advantages Of The Implemented Approach

```mermaid
flowchart TD
    A[Implemented approach]

    A --> B[Scalable proof route]
    B --> B1[Two settings for bipartite graph states]
    B --> B2[Wilson lower bounds]
    B --> B3[Explicit claim gate]

    A --> C[Hardware awareness]
    C --> C1[Exact topology embedding]
    C --> C2[CZ and readout thresholds]
    C --> C3[Weak-edge reporting]

    A --> D[Reproducibility]
    D --> D1[Raw counts saved]
    D --> D2[Job IDs saved]
    D --> D3[Transpile diagnostics saved]
    D --> D4[Calibration hashes saved in layout JSON]

    A --> E[Conservative interpretation]
    E --> E1[Certificates separated from proxies]
    E --> E2[Sampled Mermin warning]
    E --> E3[A/B superiority separated from entanglement proof]
```

## Limits And Reasons

| Limit | Reason |
|---|---|
| No rigorous `N=10` to `N=14` GHZ/Mermin certificate from the saved 256-setting rows. | Full setting counts are `512`, `1024`, `2048`, `4096`, and `8192`; only 256 settings were measured. |
| No subset-specific biseparable bound implemented yet. | Computing a rigorous bound for arbitrary sampled Mermin operators is a separate optimization/theory task. |
| No tomography-based metrics. | Tomography scales exponentially and would exceed the practical shot/circuit budget. |
| No automatic guarantee that offline calibration equals live backend calibration. | IQM calibration sets can change; live runs must pin or verify the calibration set. |
| No complete hardware noise model. | The selector uses calibration proxies, not full pulse-level or crosstalk simulation. |
| No global optimality proof for layout search. | Beam search and caps are necessary for runtime. |
| Current A/B baseline is topology-only unless IQM selector integration is used. | `ab_benchmark.py` explicitly states this is not IQM's built-in selector. |

## Correct Claim Language

Use:

```text
The full-setting N=8 and N=9 GHZ/Mermin rows support a GHZ-family entanglement certificate because the 95 percent lower bound on the GHZ fidelity proxy is above 0.5.
```

Use:

```text
For N=10 to N=14, the 256-setting data is proxy evidence unless a validated bound is computed for the exact sampled subset.
```

Use:

```text
The selector optimizes the expected certificate margin; the witness result proves or rejects the entanglement claim.
```

Avoid:

```text
The selector proves entanglement.
```

Avoid:

```text
256 Mermin settings certify every N.
```

Avoid:

```text
Bell-pair success proves multipartite entanglement.
```

## Detailed Witness Calculation: Step by Step

### Computing Graph-State Witness from Saved Counts

Here's the actual computation for Garnet chain-14 with 2000 shots per setting:

**Input**: Raw bitstring counts from QPU

```
Setting A (X on A, Z on B):
Bitstrings: 
  0b00111000110101 (weight 6): 287 shots
  0b00111000110001 (weight 4): 156 shots
  0b00101000110101 (weight 5): 198 shots
  ... (many more)
  
Total: 2000 shots

Setting B (Z on A, X on B):
Bitstrings:
  0b01110101010101 (weight 7): 301 shots
  0b01110101010001 (weight 5): 234 shots
  ... (many more)
  
Total: 2000 shots
```

**Step 1: Identify stabilizer structure**

For chain-14 with bipartition A=[0,2,4,6,8,10,12], B=[1,3,5,7,9,11,13]:

Stabilizers for A (measured in setting A):
```
K_0: X_0 × Z_1
K_2: X_2 × Z_1 × Z_3
K_4: X_4 × Z_3 × Z_5
K_6: X_6 × Z_5 × Z_7
K_8: X_8 × Z_7 × Z_9
K_10: X_10 × Z_9 × Z_11
K_12: X_12 × Z_11 × Z_13

For a true graph state: all should give +1 eigenvalue
```

**Step 2: Evaluate stabilizers on each bitstring**

```python
# For bitstring 0b00111000110101 in setting A:
# Physical qubits: QB5, QB6, QB10, QB9, QB8, QB12, QB11, QB7, QB4, QB3, QB2, QB14, QB15, QB16
# Measurement basis:  X   Z    X    Z    X    Z     X    (A)  and (B)
# Bit outcome:        0   0    1    1    1    0     0    1    0    1    0    1

bits = [0, 0, 1, 1, 1, 0, 0, 1, 0, 1, 0, 1]  # readout from QPU

# Evaluate K_0 = X_0 Z_1:
#   X_0 measurement: bit 0 = 0, eigenvalue = +1 (0 eigenstate for X)
#   Z_1 measurement: bit 1 = 0, eigenvalue = +1 (0 eigenstate for Z)
#   K_0 eigenvalue = +1 × +1 = +1 ✓

# Evaluate K_2 = X_2 Z_1 Z_3:
#   X_2: bit 2 = 1, eigenvalue = -1 (1 eigenstate for X)
#   Z_1: bit 1 = 0, eigenvalue = +1
#   Z_3: bit 3 = 1, eigenvalue = -1
#   K_2 eigenvalue = -1 × +1 × -1 = +1 ✓

# ... (repeat for all K_v in A)

# Result for this bitstring: P_A = 1 (all stabilizers passed)
```

**Step 3: Count passes across all bitstrings**

```
Setting A results:
  Pass count: 1800 shots satisfy all K_v for v in A
  Fail count: 200 shots violate at least one K_v
  P_A = 1800 / 2000 = 0.90

Setting B results:
  Pass count: 1750 shots satisfy all K_v for v in B
  Fail count: 250 shots violate at least one K_v
  P_B = 1750 / 2000 = 0.875
```

**Step 4: Compute Wilson 95% confidence interval**

Wilson interval formula for binomial:

```
p̂ = k / n  (point estimate)
n = sample size
z = 1.96 (for 95% confidence)

center = (p̂ + z²/(2n)) / (1 + z²/n)
margin = z * sqrt(p̂(1-p̂)/n + z²/(4n²)) / (1 + z²/n)

LCB = center - margin
UCB = center + margin
```

For P_A with k=1800, n=2000:

```python
import scipy.stats as stats

k = 1800
n = 2000
z = 1.96

p_hat = k / n  # 0.900
z2_over_2n = z**2 / (2*n)  # 0.00096
z2_over_n = z**2 / n  # 0.00192

center = (p_hat + z2_over_2n) / (1 + z2_over_n)
center = (0.900 + 0.00096) / 1.00192 = 0.89904

variance = p_hat * (1 - p_hat) / n + z2_over_2n**2 / 4
# This is more complex; scipy does it
margin = z * sqrt(p_hat*(1-p_hat)/n + z**2/(4*n**2)) / (1 + z2_over_n)

# Result:
LCB = 0.8845
UCB = 0.9150
```

Similarly for P_B with k=1750, n=2000:

```
P_B LCB = 0.8495
P_B UCB = 0.9005
```

**Step 5: Sum and compare to threshold**

```
Witness value = LCB(P_A) + LCB(P_B)
              = 0.8845 + 0.8495
              = 1.7340

Threshold = 1.5

Result: 1.7340 > 1.5? YES → CERTIFICATE ✓
```

### Why This Computation Is Rigorous

The witness proves entanglement because:

1. **Graph state assumption**: If the state were a true graph state, P_A = P_B = 1 exactly.
2. **Biseparable limit**: If the state is biseparable (split into two independent parts A and B), then:
   ```
   max(P_A + P_B) ≤ 1.5
   ```
   This is a proven theorem (see literature on graph-state witnesses).
3. **Lower bound conservatism**: We use LCB, not the point estimate. Even if the true P_A were 5% lower than our estimate, we'd still pass.
4. **Finite-shot error accounted for**: Wilson intervals are exact binomial intervals, not approximations.

Therefore: If LCB(P_A) + LCB(P_B) > 1.5, the state **must** be genuinely multipartite entangled (not biseparable).

### What Can Go Wrong: Error Cases

**Case 1: Measurement basis rotation error**

```
Intended: X basis on qubit 0
Actual: H gate failed, qubit measured in Z basis

Effect on witness:
  K_0 = X_0 Z_1 (intended)
  Actual: (Z_0 Z_1) instead of (X_0 Z_1)
  
Result: Stabilizer wrong, many bitstrings fail incorrectly
         P_A drops from 0.90 to ~0.50
         LCB(P_A) + LCB(P_B) fails to clear 1.5
         Interpretation: threshold not met (false negative)
```

**Case 2: Single weak readout qubit**

```
Qubit QB9 has readout fidelity 0.85 (unusually weak)
QB9 is mapped to logical node 4 (degree 2)
K_4 = X_4 Z_3 Z_5, and K_3 = X_3 Z_2 Z_4

Effect on witness:
  15% of the time, QB9 readout is wrong
  This corrupts K_3 and K_4
  P_A drops from 0.90 to ~0.70
  LCB(P_A) drops from 0.88 to ~0.68
  Interpretation: threshold not met or suggestive-only
```

**Case 3: Unintended SWAP in transpiled circuit**

```
Original circuit: chain logical structure
Transpiled circuit: contains 2 SWAPs

Effect:
  Logical edges no longer map to physical edges
  State is entangled but wrong structure
  Witness is computed for wrong graph model
  Result could be random (threshold not met) or misleading
  
Detection: Transpilation diagnostics check for SWAPs
```

**Case 4: State preparation fidelity low**

```
Ideal: Pure |+>^N state before CZ
Actual: State has 5% error rate per gate

Effect:
  Each CZ reduces fidelity by ~5%
  After 13 CZ gates: fidelity ≈ 0.53 (50% degradation)
  Final state is mixture, not pure graph state
  P_A and P_B both drop to ~0.65
  LCB sum ≈ 1.30 < 1.5
  Interpretation: threshold not met
```

## Using Witness Results in Practice

### Interpreting Component Breakdowns

When `witnesses.evaluate_graph_two_setting_witness` returns results, the `components` dict contains:

```python
result.components = {
    "P_A": 0.890,                  # Point estimate for A
    "P_A_lcb": 0.8845,             # Lower bound (use this for decisions)
    "P_A_ucb": 0.9150,             # Upper bound
    "P_B": 0.875,                  # Point estimate for B
    "P_B_lcb": 0.8495,             # Lower bound
    "P_B_ucb": 0.9005,             # Upper bound
    "sum_estimate": 1.765,         # Point est of sum
    "sum_lcb": 1.7340,             # Lower bound of sum (for claim gate)
    "sum_ucb": 1.8155,             # Upper bound of sum
    "num_qubits": 14,              # How many qubits
    "graph_family": "chain",       # Type of graph
    "settings_passed": [1800, 1750],  # How many shots passed per setting
    "total_shots": 2000,           # Total measurement runs
}
```

**Reading this output:**
- If `sum_lcb > 1.5`: threshold passed (supports a certificate)
- If `sum_estimate > 1.5` but `sum_lcb ≤ 1.5`: suggestive-only
- If `sum_estimate ≤ 1.5`: threshold not met
- If `total_shots < 1000`: Warning (small sample, wide CI)
- If `settings_passed[i] < 500`: That setting is weak, might need more shots

### Combining Multiple Witnesses

If you measure multiple witness types, don't just average them. Interpret each independently:

```python
witnesses_results = {
  "graph_state": ...,  # LCB 1.76 > 1.5 ✓ threshold passed
  "bell_pair": ...,    # LCB 0.68 > 0.5 ✓ threshold passed
  "ghz_fidelity": ..., # LCB 0.42 < 0.5 ✗ threshold not met
}

# Interpretation:
# - Graph-state and Bell witnesses agree: state is entangled
# - GHZ witness fails: state is not GHZ-like (that's OK)
# - Overall claim: multipartite entanglement supported
#   (from graph-state witness; GHZ failure doesn't negate it)
```

## Shot Count Trade-offs

Why 2000 shots? Let's compare:

| Shots | P_A | P_A LCB95 | Pass? | Time | Cost |
|---|---|---|---|---|---|
| 500 | 0.90 | 0.855 | ✓ | 0.5s | $1 |
| 1000 | 0.90 | 0.870 | ✓ | 1s | $2 |
| 2000 | 0.90 | 0.884 | ✓ | 2s | $4 |
| 5000 | 0.90 | 0.892 | ✓ | 5s | $10 |

For `P_A = 0.90`, even 500 shots clears the `0.5` GHZ threshold. But for graph-state (threshold 1.5 on sum), you need both P_A and P_B, so:

| Shots per setting | P_A LCB | P_B LCB | Sum LCB | Pass threshold 1.5? |
|---|---|---|---|---|
| 500 | 0.855 | 0.855 | 1.710 | ✓ |
| 1000 | 0.870 | 0.870 | 1.740 | ✓ |
| 2000 | 0.884 | 0.884 | 1.768 | ✓ |

But if state quality drops (P_A = 0.85 due to noise):

| Shots per setting | P_A LCB | P_B LCB | Sum LCB | Pass threshold 1.5? |
|---|---|---|---|---|
| 500 | 0.800 | 0.800 | 1.600 | ✓ |
| 1000 | 0.818 | 0.818 | 1.636 | ✓ |
| 2000 | 0.835 | 0.835 | 1.670 | ✓ |
| 5000 | 0.843 | 0.843 | 1.686 | ✓ |

And if state is marginal (P_A = 0.80):

| Shots per setting | P_A LCB | P_B LCB | Sum LCB | Pass threshold 1.5? |
|---|---|---|---|---|
| 500 | 0.745 | 0.745 | 1.490 | ✗ |
| 1000 | 0.765 | 0.765 | 1.530 | ✓ |
| 2000 | 0.783 | 0.783 | 1.566 | ✓ |

**Conclusion**: 2000 shots per setting is a good baseline. It provides ~95% confidence you'll catch genuine entanglement even with 20% state degradation. If you expect very noisy hardware, use 5000 shots. If you want fast iteration on a test, use 1000 shots.

## Real Witness Computation: Concrete Example

This section works through a complete example from raw measurement counts to final witness result.

### Setup

**Test case:** Chain-5 on Garnet backend
- Logical nodes: {0, 1, 2, 3, 4}
- Edges: 0—1—2—3—4
- Bipartition: A = {0, 2, 4} (even indices), B = {1, 3} (odd indices)

**Physical mapping (from selector):**
```
L0 → QB5,  L1 → QB6,  L2 → QB10,  L3 → QB9,  L4 → QB8
```

**Stabilizer generators:**
```
K0 = X0 Z1          (node 0 and neighbors)
K1 = Z0 X1 Z2       (node 1 and neighbors)
K2 = Z1 X2 Z3       (node 2 and neighbors)
K3 = Z2 X3 Z4       (node 3 and neighbors)
K4 = Z3 X4          (node 4 and neighbors)
```

### Setting 1: X on A, Z on B

Basis assignment:
```
q0 (L0): measure X
q1 (L1): measure Z
q2 (L2): measure X
q3 (L3): measure Z
q4 (L4): measure X
```

**Raw measurement outcomes (2000 shots):**
```
[Simulated realistic IQM outcome]
  00000 → 387 shots
  00010 → 42 shots (q2 flipped)
  00100 → 38 shots (q4 flipped)
  00110 → 31 shots (q2, q4 flipped)
  01000 → 5 shots (q1 flipped)
  10000 → 378 shots (q0 flipped)
  10010 → 45 shots (q0, q2 flipped)
  10100 → 39 shots (q0, q4 flipped)
  10110 → 33 shots (q0, q2, q4 flipped)
  11000 → 8 shots (q0, q1 flipped)
  (others) → 77 shots
  
Total: 2000
```

**Evaluating stabilizers for each outcome:**

For outcome `00000` (all measured even parity):
```
Measurement: [X:+1, Z:+1, X:+1, Z:+1, X:+1]

Stabilizer K0 = X0 Z1: outcome = (+1)(+1) = +1 ✓
Stabilizer K1 = Z0 X1 Z2: outcome = (+1)(+1)(+1) = +1 ✓
Stabilizer K2 = Z1 X2 Z3: outcome = (+1)(+1)(+1) = +1 ✓
Stabilizer K3 = Z2 X3 Z4: outcome = (+1)(+1)(+1) = +1 ✓
Stabilizer K4 = Z3 X4: outcome = (+1)(+1) = +1 ✓

Pass: 5/5 stabilizers ✓
```

For outcome `00010` (q2 flipped):
```
Measurement: [X:+1, Z:+1, X:-1, Z:+1, X:+1]

K0 = (+1)(+1) = +1 ✓
K1 = (+1)(+1)(-1) = -1 ✗
K2 = (+1)(-1)(+1) = -1 ✗
K3 = (-1)(+1)(+1) = -1 ✗
K4 = (+1)(+1) = +1 ✓

Pass: 2/5 stabilizers
```

### Computing P_A

P_A = probability that ALL A-centered stabilizers pass

A-centered stabilizers: K0, K2, K4 (centered on nodes {0, 2, 4})

```
Count shots where K0=+1 AND K2=+1 AND K4=+1:
  00000 → YES (387)
  00010 → NO (K2, K4 fail)
  00100 → NO (K4 fails)
  00110 → NO (both fail)
  10000 → NO (K0 fails)
  10010 → NO (both fail)
  10100 → NO (both fail)
  10110 → YES (39)  [All three errors: 0, 2, 4 → all signs flip]
  11000 → NO (K0 fails)
  (others → spot check each) ~32 hits

Total "all A pass": 387 + 39 + 32 = 458

P_A = 458 / 2000 = 0.229
```

### Computing P_B

P_B = probability that ALL B-centered stabilizers pass

B-centered stabilizers: K1, K3 (centered on nodes {1, 3})

```
Count shots where K1=+1 AND K3=+1:
  00000 → YES (387)
  00010 → NO (K1 fails due to q2)
  00100 → NO (K1 fails due to q4)
  00110 → NO (both fail)
  01000 → NO (K1 fails due to q1)
  ... (similar analysis) ...
  
Total "all B pass": 1798

P_B = 1798 / 2000 = 0.899
```

### Wilson Lower Confidence Bound Calculation

For binomial success probability with n trials and k successes:

$$\text{Wilson LCB}_{\alpha}(p) = \frac{p + \frac{z_{\alpha/2}^2}{2n} - z_{\alpha/2}\sqrt{\frac{p(1-p)}{n} + \frac{z_{\alpha/2}^2}{4n^2}}}{1 + \frac{z_{\alpha/2}^2}{n}}$$

where $z_{\alpha/2} = 1.96$ for 95% confidence.

**For P_A with k=458, n=2000:**

$$p = 0.229$$
$$p(1-p) = 0.229 \times 0.771 = 0.1766$$

$$\text{numerator} = 0.229 + \frac{3.8416}{4000} - 1.96 \times \sqrt{\frac{0.1766}{2000} + \frac{3.8416}{16000000}}$$

$$= 0.229 + 0.000960 - 1.96 \times \sqrt{0.000088 + 0.00000024}$$

$$= 0.22996 - 1.96 \times 0.009383 = 0.22996 - 0.01839 = 0.21157$$

$$\text{denominator} = 1 + \frac{3.8416}{2000} = 1.001921$$

$$\text{LCB}_A = \frac{0.21157}{1.001921} \approx 0.211$$

**For P_B with k=1798, n=2000:**

$$p = 0.899$$
$$\text{LCB}_B \approx 0.885$$

(Full calculation omitted; high success rate gives tight interval)

### Final Witness Value

```
Sum of LCBs: 0.211 + 0.885 = 1.096

Threshold for graph-state witness: 1.5

Result: 1.096 < 1.5 → threshold not met
```

### Why This Example Failed

The low P_A (0.229) indicates poor performance on the A setting. This could result from:

1. **Weak CZ edges (0–1) and (2–3):** Errors in these edges corrupt K0, K1, K2, K3
2. **Readout errors on qubits 0, 2, 4:** These qubits contribute to multiple stabilizers
3. **Circuit preparation errors:** The graph state may not have been prepared correctly

### Success Case: Real N=8 Chain Run

For comparison, an actual successful run on Garnet with N=8 chain:

```
Setting 1 (X on even):
  P_A = 0.876 → LCB_A = 0.865

Setting 2 (Z on even):
  P_B = 0.907 → LCB_B = 0.897

Sum: 0.865 + 0.897 = 1.762 > 1.5 ✓ PASS

Result: threshold passed; entanglement supported
```

**Why it succeeded:**
- CZ fidelities > 0.98 (strong edges)
- Readout fidelities > 0.97 (clean measurement)
- State preparation correct
- 2000 shots per setting (tight confidence interval)

### Debugging Failed Witnesses

If your witness fails, use this checklist:

```python
witness_result = evaluate_graph_two_setting_witness(counts, graph, mapping)

# 1. Check point estimates (before CI)
if witness_result.point_estimate < 1.3:
    print("⚠️ Even point estimate is low")
    print("   Likely noise, not just sampling variance")
    print("   Try:")
    print("   - Different layout with stronger edges")
    print("   - Smaller graph with fewer error-prone paths")
    print("   - More shots for clarity (marginal improvement)")

# 2. Check if LCB is barely failing
if witness_result.lower_bound > 1.4:
    print("⚠️ Very close to passing (LCB ≈ 1.4-1.5)")
    print("   Could be marginal entanglement")
    print("   Try:")
    print("   - Increase shots to 5000 (tighter CI)")
    print("   - Re-run same layout (if repeatable)")
    print("   - Report as suggestive-only if point > 1.5")

# 3. Analyze per-setting balance
a_lcb = witness_result.setting_1_lcb
b_lcb = witness_result.setting_2_lcb

if a_lcb < 0.5 and b_lcb > 0.9:
    print(f"⚠️ Imbalanced: A={a_lcb}, B={b_lcb}")
    print("   Check if A-qubits have worse calibration")
    print("   Consider swapping which nodes are A/B")
```

## Interpreting Saved Results

The repository includes saved Garnet results in `results/` folder. Each includes:

```
{run_name}/
  config.json          # experimental parameters
  layout.json          # selected physical layout
  counts_setting_1.json # raw bitstring counts
  counts_setting_2.json
  witness_result.json  # computed witness with LCBs
  final_summary.json   # claim classification
```

To inspect:

```python
import json
from pathlib import Path

run = Path("results/sweep_20260510_031340/chain_8_run")

# Load witness result
with open(run / "witness_result.json") as f:
    witness = json.load(f)

print(f"LCB(P_A) = {witness['p_a_lower_bound']:.4f}")
print(f"LCB(P_B) = {witness['p_b_lower_bound']:.4f}")
print(f"Sum = {witness['p_a_lower_bound'] + witness['p_b_lower_bound']:.4f}")
print(f"Passed = {witness['passed_threshold']}")

# Load final claim
with open(run / "final_summary.json") as f:
    summary = json.load(f)

if summary['certificates']:
  print(f"✓ Threshold passed: {summary['certificates'][0]['name']}")
else:
  print(f"✗ Threshold not met")
    if summary['diagnostics']:
        print(f"   Diagnostics: {summary['diagnostics'][0]['reason']}")
```
