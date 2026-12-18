### Infeasible walk, iteration budgets

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 86.13 | 1.08 | 83.9–87.2 | +0.07 ± 0.54 | +0.07 (sd 0.16; 2/8 ahead) | within noise | 1.5 |
| 2 | infeasible_operators="partial" infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 86.13 | 1.08 | 83.9–87.2 | +0.07 ± 0.54 | +0.07 (sd 0.16; 2/8 ahead) | within noise | 2.0 |
| 3 | infeasible_walk=true | 8/8 | 8/8 | 86.07 | 1.09 | 83.9–87.2 | +0.02 ± 0.54 | +0.02 (sd 0.04; 1/8 ahead) | within noise | 1.4 |
| 4 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 86.07 | 1.09 | 83.9–87.2 | +0.02 ± 0.54 | +0.02 (sd 0.04; 1/8 ahead) | within noise | 1.5 |
| 5 | defaults **(default)** | 8/8 | 8/8 | 86.05 | 1.07 | 83.9–87.2 | – | – | – | 1.4 |
| 6 | infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 85.76 | 1.05 | 83.9–87.1 | -0.29 ± 0.53 | -0.29 (sd 0.53; 2/8 ahead) | within noise | 1.5 |
| 7 | infeasible_operators="partial" infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 85.64 | 0.94 | 83.9–87.1 | -0.41 ± 0.50 | -0.41 (sd 0.50; 1/8 ahead) | within noise | 2.0 |
| 8 | infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 85.35 | 1.34 | 83.2–87.1 | -0.70 ± 0.61 | -0.70 (sd 0.81; 1/8 ahead) | within noise | 1.6 |
| 9 | infeasible_operators="partial" infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 85.16 | 1.28 | 83.2–87.1 | -0.89 ± 0.59 | -0.89 (sd 0.76; 1/8 ahead) | within noise | 2.0 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_walk=true | 8/8 | 8/8 | 87.04 | 0.86 | 85.7–88.2 | +0.21 ± 0.38 | +0.21 (sd 0.41; 4/8 ahead) | within noise | 17.5 |
| 2 | infeasible_operators="partial" infeasible_walk=true | 8/8 | 8/8 | 86.94 | 0.81 | 85.7–88.2 | +0.11 ± 0.36 | +0.11 (sd 0.37; 3/8 ahead) | within noise | 21.8 |
| 3 | defaults **(default)** | 8/8 | 8/8 | 86.83 | 0.64 | 85.6–87.4 | – | – | – | 17.0 |
| 4 | infeasible_operators="partial" infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 86.76 | 0.65 | 85.7–87.4 | -0.07 ± 0.32 | -0.07 (sd 0.13; 1/8 ahead) | within noise | 18.4 |
| 5 | infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 86.71 | 0.68 | 85.7–87.4 | -0.12 ± 0.33 | -0.12 (sd 0.57; 2/8 ahead) | within noise | 17.2 |
| 6 | infeasible_operators="partial" infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 86.53 | 0.74 | 85.1–87.4 | -0.30 ± 0.35 | -0.30 (sd 0.37; 1/8 ahead) | within noise | 11.7 |
| 7 | infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 85.97 | 0.40 | 85.5–86.6 | -0.86 ± 0.27 | -0.86 (sd 0.49; 0/8 ahead) | worse | 18.2 |
| 8 | infeasible_operators="partial" infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 85.59 | 0.80 | 84.3–87.1 | -1.24 ± 0.36 | -1.24 (sd 0.61; 0/8 ahead) | worse | 13.8 |
| 9 | infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 85.32 | 0.38 | 84.5–85.7 | -1.51 ± 0.26 | -1.51 (sd 0.79; 1/8 ahead) | worse | 22.2 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Infeasible walk, 60000 iterations

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_walk=true | 8/8 | 8/8 | 88.22 | 0.57 | 87.3–88.8 | +0.08 ± 0.27 | +0.08 (sd 0.59; 6/8 ahead) | within noise | 46.5 |
| 2 | defaults **(default)** | 8/8 | 8/8 | 88.14 | 0.50 | 87.4–88.8 | – | – | – | 45.2 |
| 3 | infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 87.92 | 0.48 | 87.3–88.5 | -0.22 ± 0.25 | -0.22 (sd 0.60; 3/8 ahead) | within noise | 42.3 |
| 4 | infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 87.70 | 0.50 | 86.7–88.3 | -0.44 ± 0.25 | -0.44 (sd 0.82; 4/8 ahead) | within noise | 31.8 |
| 5 | infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 86.68 | 0.42 | 86.1–87.2 | -1.46 ± 0.23 | -1.46 (sd 0.42; 0/8 ahead) | worse | 34.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Infeasible walk, 30 s

#### 2026 / local / 30 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | infeasible_walk=true | 8/8 | 8/8 | 88.20 | 0.60 | 87.3–88.9 | +0.32 ± 0.25 | +0.32 (sd 0.51; 7/8 ahead) | within noise | 30.3 |
| 2 | infeasible_temperature_scale=10.0 infeasible_walk=true | 8/8 | 8/8 | 87.98 | 0.65 | 86.7–88.6 | +0.09 ± 0.27 | +0.09 (sd 0.61; 4/8 ahead) | within noise | 30.3 |
| 3 | defaults **(default)** | 8/8 | 8/8 | 87.88 | 0.37 | 87.3–88.4 | – | – | – | 30.3 |
| 4 | infeasible_temperature_scale=30.0 infeasible_walk=true | 8/8 | 8/8 | 87.78 | 0.31 | 87.5–88.5 | -0.11 ± 0.17 | -0.11 (sd 0.44; 3/8 ahead) | within noise | 30.3 |
| 5 | infeasible_temperature_scale=100.0 infeasible_walk=true | 8/8 | 8/8 | 86.45 | 0.70 | 85.6–87.2 | -1.44 ± 0.28 | -1.44 (sd 0.75; 0/8 ahead) | worse | 30.2 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
