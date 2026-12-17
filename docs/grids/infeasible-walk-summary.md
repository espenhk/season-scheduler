### Infeasible walk, iteration budgets

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s | Moves/s | First feasible s (median) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_operators="all" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.34 | 0.74 | 85.1–87.7 | +0.17 ± 0.32 | +0.17 ± 0.12 | 3/8 | within noise | 0.9 | 4774 | 0.02 |
| 2 | infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.29 | 0.57 | 85.1–86.8 | +0.12 ± 0.27 | +0.12 ± 0.08 | 3/8 | within noise | 0.9 | 4515 | 0.02 |
| 3 | infeasible_operators="partial" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.29 | 0.57 | 85.1–86.8 | +0.12 ± 0.27 | +0.12 ± 0.08 | 3/8 | within noise | 0.9 | 4664 | 0.01 |
| 4 | infeasible_walk=true | 8/8 | 8/8 | 86.23 | 0.57 | 85.1–86.8 | +0.07 ± 0.27 | +0.07 ± 0.05 | 3/8 | within noise | 0.9 | 4499 | 0.02 |
| 5 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 86.23 | 0.57 | 85.1–86.8 | +0.07 ± 0.27 | +0.07 ± 0.05 | 3/8 | within noise | 0.8 | 4944 | 0.01 |
| 6 | infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.22 | 0.57 | 85.1–86.8 | +0.06 ± 0.27 | +0.06 ± 0.05 | 2/8 | within noise | 0.9 | 4456 | 0.02 |
| 7 | infeasible_operators="partial" infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.22 | 0.57 | 85.1–86.8 | +0.06 ± 0.27 | +0.06 ± 0.05 | 2/8 | within noise | 0.8 | 4886 | 0.01 |
| 8 | infeasible_operators="all" infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.21 | 0.79 | 84.9–87.7 | +0.05 ± 0.33 | +0.05 ± 0.14 | 1/8 | within noise | 1.3 | 3117 | 0.02 |
| 9 | infeasible_operators="all" infeasible_walk=true | 8/8 | 8/8 | 86.20 | 0.81 | 84.8–87.7 | +0.04 ± 0.34 | +0.04 ± 0.14 | 1/8 | within noise | 1.0 | 4046 | 0.01 |
| 10 | defaults **(default)** | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | – | – | – | – | 0.9 | 4628 | 0.02 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s | Moves/s | First feasible s (median) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.80 | 0.26 | 86.4–87.2 | +0.03 ± 0.17 | +0.03 ± 0.13 | 3/8 | within noise | 7.0 | 2140 | 0.07 |
| 2 | defaults **(default)** | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | – | – | – | – | 7.0 | 2162 | 0.07 |
| 3 | infeasible_walk=true | 8/8 | 8/8 | 86.71 | 0.22 | 86.4–87.0 | -0.06 ± 0.16 | -0.06 ± 0.17 | 3/8 | within noise | 7.1 | 2103 | 0.07 |
| 4 | infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.71 | 0.22 | 86.4–87.0 | -0.06 ± 0.16 | -0.06 ± 0.17 | 3/8 | within noise | 6.9 | 2178 | 0.08 |
| 5 | infeasible_operators="partial" infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.68 | 0.28 | 86.3–87.1 | -0.09 ± 0.17 | -0.09 ± 0.09 | 1/8 | within noise | 7.3 | 2063 | 0.07 |
| 6 | infeasible_operators="partial" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.66 | 0.37 | 86.0–87.2 | -0.11 ± 0.19 | -0.11 ± 0.07 | 0/8 | within noise | 7.3 | 2042 | 0.07 |
| 7 | infeasible_operators="all" infeasible_walk=true | 8/8 | 8/8 | 86.66 | 0.20 | 86.4–87.0 | -0.11 ± 0.16 | -0.11 ± 0.16 | 2/8 | within noise | 7.0 | 2143 | 0.07 |
| 8 | infeasible_operators="all" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.65 | 0.39 | 86.0–87.2 | -0.12 ± 0.20 | -0.12 ± 0.08 | 1/8 | within noise | 6.9 | 2163 | 0.07 |
| 9 | infeasible_operators="all" infeasible_penalty=3.0 infeasible_walk=true | 8/8 | 8/8 | 86.62 | 0.21 | 86.3–87.0 | -0.15 ± 0.16 | -0.15 ± 0.16 | 1/8 | within noise | 6.7 | 2244 | 0.07 |
| 10 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 86.59 | 0.30 | 86.0–87.0 | -0.18 ± 0.18 | -0.18 ± 0.09 | 0/8 | within noise | 7.1 | 2106 | 0.07 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

### Infeasible walk, 60000 iterations and 30 s

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s | Moves/s | First feasible s (median) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_operators="partial" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 87.99 | 0.26 | 87.5–88.4 | +0.03 ± 0.21 | +0.03 ± 0.13 | 4/8 | within noise | 28.8 | 2088 | 0.17 |
| 2 | defaults **(default)** | 8/8 | 8/8 | 87.96 | 0.52 | 87.5–89.1 | – | – | – | – | 48.9 | 1326 | 0.25 |
| 3 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 87.93 | 0.29 | 87.5–88.4 | -0.04 ± 0.21 | -0.04 ± 0.12 | 3/8 | within noise | 28.4 | 2115 | 0.19 |
| 4 | infeasible_walk=true | 8/8 | 8/8 | 87.88 | 0.36 | 87.4–88.4 | -0.08 ± 0.22 | -0.08 ± 0.18 | 4/8 | within noise | 37.3 | 1683 | 0.29 |
| 5 | infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 87.85 | 0.37 | 87.4–88.4 | -0.12 ± 0.22 | -0.12 ± 0.21 | 3/8 | within noise | 29.1 | 2067 | 0.17 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

### Infeasible walk, 30 s

#### 2026 / local / 30 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s | Moves/s | First feasible s (median) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_operators="partial" infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 88.01 | 0.26 | 87.6–88.4 | +0.14 ± 0.24 | +0.14 ± 0.15 | 6/8 | within noise | 30.3 | 2015 | 0.07 |
| 2 | infeasible_walk=true | 8/8 | 8/8 | 87.90 | 0.49 | 87.1–88.8 | +0.02 ± 0.28 | +0.02 ± 0.19 | 4/8 | within noise | 30.3 | 2051 | 0.06 |
| 3 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 87.89 | 0.31 | 87.4–88.3 | +0.02 ± 0.25 | +0.02 ± 0.16 | 4/8 | within noise | 30.3 | 2045 | 0.06 |
| 4 | defaults **(default)** | 8/8 | 8/8 | 87.87 | 0.62 | 87.2–89.1 | – | – | – | – | 30.3 | 2047 | 0.06 |
| 5 | infeasible_penalty=30.0 infeasible_walk=true | 8/8 | 8/8 | 87.84 | 0.48 | 87.1–88.8 | -0.04 ± 0.28 | -0.04 ± 0.22 | 4/8 | within noise | 30.3 | 1998 | 0.06 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.
