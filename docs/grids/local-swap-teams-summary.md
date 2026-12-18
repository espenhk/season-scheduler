### swap_teams weight, 0.08 against zero

#### 2026 / local / 6000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | pre-#148 mix (swap 0.08) (operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08]) | 8/8 | 8/8 | 85.47 | 0.66 | 84.5–86.7 | +0.23 ± 0.30 | +0.23 (sd 0.52; 5/8 ahead) | within noise | 3.4 |
| 2 | defaults **(default)** | 8/8 | 8/8 | 85.24 | 0.55 | 84.2–85.9 | – | – | – | 3.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.25 | 0.46 | 86.4–87.8 | – | – | – | 9.1 |
| 2 | pre-#148 mix (swap 0.08) (operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08]) | 8/8 | 8/8 | 86.99 | 0.44 | 86.1–87.5 | -0.27 ± 0.23 | -0.27 (sd 0.35; 2/8 ahead) | within noise | 13.7 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.81 | 0.32 | 87.5–88.4 | – | – | – | 20.2 |
| 2 | pre-#148 mix (swap 0.08) (operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08]) | 8/8 | 8/8 | 87.46 | 0.46 | 86.6–88.2 | -0.35 ± 0.20 | -0.35 (sd 0.47; 1/8 ahead) | within noise | 20.7 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
