### swap_teams weight, 0.08 against zero

#### 2026 / local / 6000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 8/8 | 8/8 | 85.47 | 0.66 | 84.5–86.7 | +0.23 ± 0.30 | within noise | 7.6 |
| 2 | defaults **(default)** | 8/8 | 8/8 | 85.24 | 0.55 | 84.2–85.9 | – | – | 6.6 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

#### 2026 / local / 20000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.25 | 0.46 | 86.4–87.8 | – | – | 17.8 |
| 2 | operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 8/8 | 8/8 | 86.99 | 0.44 | 86.1–87.5 | -0.27 ± 0.23 | within noise | 20.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).

#### 2026 / local / 20 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.46 | 0.53 | 86.4–88.2 | – | – | 20.4 |
| 2 | operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 8/8 | 8/8 | 86.90 | 0.49 | 86.0–87.5 | -0.56 ± 0.25 | worse | 20.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible).
