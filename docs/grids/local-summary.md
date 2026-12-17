### Restarts x start temperature

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | start_temperature=0.25 | 5/5 | 5/5 | 86.66 | 0.41 | 86.3–87.2 | +0.19 ± 0.24 | within noise | 1.5 |
| 2 | defaults **(default)** | 5/5 | 5/5 | 86.48 | 0.34 | 86.1–86.8 | – | – | 1.7 |
| 3 | restarts=8 | 5/5 | 5/5 | 86.45 | 0.42 | 86.0–87.1 | -0.03 ± 0.24 | within noise | 1.7 |
| 4 | restarts=2 start_temperature=1.0 | 5/5 | 5/5 | 86.42 | 1.39 | 84.0–87.4 | -0.06 ± 0.64 | within noise | 1.4 |
| 5 | restarts=8 start_temperature=0.25 | 5/5 | 5/5 | 86.41 | 0.49 | 85.9–87.2 | -0.06 ± 0.27 | within noise | 1.7 |
| 6 | start_temperature=1.0 | 5/5 | 5/5 | 86.40 | 0.73 | 85.4–87.1 | -0.08 ± 0.36 | within noise | 1.7 |
| 7 | restarts=8 start_temperature=1.0 | 5/5 | 5/5 | 86.23 | 0.54 | 85.7–87.1 | -0.25 ± 0.29 | within noise | 1.9 |
| 8 | restarts=2 start_temperature=0.25 | 5/5 | 5/5 | 86.18 | 1.36 | 83.8–87.2 | -0.29 ± 0.63 | within noise | 1.3 |
| 9 | restarts=2 | 5/5 | 5/5 | 86.11 | 1.19 | 84.1–87.2 | -0.37 ± 0.55 | within noise | 1.3 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 3/3 | 3/3 | 87.28 | 0.10 | 87.2–87.4 | – | – | 17.3 |
| 2 | restarts=2 start_temperature=0.25 | 3/3 | 3/3 | 87.22 | 0.68 | 86.5–87.8 | -0.07 ± 0.40 | within noise | 14.2 |
| 3 | start_temperature=0.25 | 3/3 | 3/3 | 87.17 | 0.33 | 86.8–87.4 | -0.11 ± 0.20 | within noise | 9.3 |
| 4 | restarts=8 start_temperature=1.0 | 3/3 | 3/3 | 87.16 | 0.35 | 86.9–87.5 | -0.12 ± 0.21 | within noise | 9.6 |
| 5 | start_temperature=1.0 | 3/3 | 3/3 | 87.11 | 0.36 | 86.7–87.4 | -0.18 ± 0.21 | within noise | 9.0 |
| 6 | restarts=2 | 3/3 | 3/3 | 86.99 | 0.33 | 86.6–87.2 | -0.29 ± 0.20 | within noise | 9.1 |
| 7 | restarts=8 | 3/3 | 3/3 | 86.93 | 0.53 | 86.4–87.5 | -0.35 ± 0.31 | within noise | 9.5 |
| 8 | restarts=8 start_temperature=0.25 | 3/3 | 3/3 | 86.76 | 0.32 | 86.4–87.0 | -0.52 ± 0.19 | worse | 8.6 |
| 9 | restarts=2 start_temperature=1.0 | 3/3 | 3/3 | 86.38 | 0.45 | 86.0–86.8 | -0.90 ± 0.26 | worse | 9.4 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

### End temperature x operator base weights

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.02 | 5/5 | 5/5 | 86.55 | 0.46 | 86.0–87.2 | +0.08 ± 0.25 | within noise | 0.8 |
| 2 | defaults **(default)** | 5/5 | 5/5 | 86.48 | 0.34 | 86.1–86.8 | – | – | 1.7 |
| 3 | operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.47 | 0.37 | 86.0–86.9 | -0.01 ± 0.22 | within noise | 0.7 |
| 4 | end_temperature=0.02 operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.47 | 0.23 | 86.3–86.8 | -0.01 ± 0.18 | within noise | 0.7 |
| 5 | end_temperature=0.1 operator_base_weights=[0.7,0.15,0.1,0.05] | 5/5 | 5/5 | 86.41 | 0.31 | 86.1–86.9 | -0.06 ± 0.21 | within noise | 0.7 |
| 6 | end_temperature=0.1 operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.88 | 85.0–87.1 | -0.11 ± 0.42 | within noise | 1.0 |
| 7 | end_temperature=0.02 operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.87 | 85.0–87.1 | -0.12 ± 0.42 | within noise | 0.9 |
| 8 | operator_base_weights=[0.4,0.3,0.2,0.1] | 5/5 | 5/5 | 86.36 | 0.87 | 85.0–87.1 | -0.12 ± 0.42 | within noise | 0.8 |
| 9 | end_temperature=0.1 | 5/5 | 5/5 | 86.22 | 0.44 | 85.7–86.8 | -0.25 ± 0.25 | within noise | 0.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.02 | 3/3 | 3/3 | 87.32 | 0.15 | 87.2–87.5 | +0.04 ± 0.11 | within noise | 9.4 |
| 2 | defaults **(default)** | 3/3 | 3/3 | 87.28 | 0.10 | 87.2–87.4 | – | – | 17.3 |
| 3 | operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.25 | 0.35 | 86.9–87.5 | -0.03 ± 0.21 | within noise | 9.1 |
| 4 | end_temperature=0.1 operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.20 | 0.43 | 86.7–87.5 | -0.08 ± 0.25 | within noise | 9.2 |
| 5 | end_temperature=0.1 | 3/3 | 3/3 | 87.20 | 0.14 | 87.1–87.4 | -0.08 ± 0.10 | within noise | 8.9 |
| 6 | end_temperature=0.02 operator_base_weights=[0.4,0.3,0.2,0.1] | 3/3 | 3/3 | 87.19 | 0.30 | 87.0–87.5 | -0.09 ± 0.19 | within noise | 9.8 |
| 7 | operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 87.03 | 0.87 | 86.2–87.9 | -0.26 ± 0.51 | within noise | 8.0 |
| 8 | end_temperature=0.1 operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 87.01 | 0.92 | 86.1–87.9 | -0.28 ± 0.53 | within noise | 8.3 |
| 9 | end_temperature=0.02 operator_base_weights=[0.7,0.15,0.1,0.05] | 3/3 | 3/3 | 86.98 | 0.93 | 86.1–87.9 | -0.30 ± 0.54 | within noise | 8.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).
