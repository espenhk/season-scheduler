### Restarts x start temperature

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | restarts=2 start_temperature=1.0 | 5/5 | 5/5 | 86.38 | 1.14 | 84.7–87.8 | +0.14 ± 0.59 | +0.14 (sd 0.55; 2/5 ahead) | within noise | 1.0 |
| 2 | defaults **(default)** | 5/5 | 5/5 | 86.24 | 0.67 | 85.1–86.8 | – | – | – | 1.1 |
| 3 | restarts=8 start_temperature=1.0 | 5/5 | 5/5 | 86.21 | 1.12 | 84.7–87.4 | -0.02 ± 0.59 | -0.02 (sd 0.77; 2/5 ahead) | within noise | 1.4 |
| 4 | restarts=2 start_temperature=0.25 | 5/5 | 5/5 | 86.20 | 0.91 | 84.7–87.0 | -0.03 ± 0.51 | -0.03 (sd 0.28; 1/5 ahead) | within noise | 1.1 |
| 5 | start_temperature=1.0 | 5/5 | 5/5 | 86.14 | 0.87 | 84.6–86.9 | -0.10 ± 0.49 | -0.10 (sd 0.37; 1/5 ahead) | within noise | 1.3 |
| 6 | start_temperature=0.25 | 5/5 | 5/5 | 86.04 | 0.87 | 84.6–86.8 | -0.20 ± 0.49 | -0.20 (sd 0.27; 0/5 ahead) | within noise | 1.3 |
| 7 | restarts=2 | 5/5 | 5/5 | 86.01 | 0.88 | 84.7–86.8 | -0.23 ± 0.50 | -0.23 (sd 0.36; 1/5 ahead) | within noise | 1.0 |
| 8 | restarts=8 | 5/5 | 5/5 | 85.94 | 0.96 | 84.3–86.8 | -0.30 ± 0.53 | -0.30 (sd 0.32; 1/5 ahead) | within noise | 1.3 |
| 9 | restarts=8 start_temperature=0.25 | 5/5 | 5/5 | 85.93 | 0.96 | 84.3–86.7 | -0.31 ± 0.52 | -0.31 (sd 0.32; 0/5 ahead) | within noise | 1.5 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | restarts=2 | 3/3 | 3/3 | 87.40 | 0.27 | 87.2–87.7 | +0.43 ± 0.42 | +0.43 (sd 0.63; 2/3 ahead) | within noise | 12.6 |
| 2 | start_temperature=1.0 | 3/3 | 3/3 | 87.34 | 1.24 | 86.0–88.4 | +0.37 ± 0.82 | +0.37 (sd 0.56; 2/3 ahead) | within noise | 9.6 |
| 3 | restarts=2 start_temperature=0.25 | 3/3 | 3/3 | 87.19 | 0.05 | 87.1–87.2 | +0.22 ± 0.40 | +0.22 (sd 0.67; 1/3 ahead) | within noise | 13.1 |
| 4 | defaults **(default)** | 3/3 | 3/3 | 86.97 | 0.68 | 86.2–87.5 | – | – | – | 14.3 |
| 5 | restarts=2 start_temperature=1.0 | 3/3 | 3/3 | 86.94 | 0.68 | 86.2–87.4 | -0.03 ± 0.56 | -0.03 (sd 0.11; 1/3 ahead) | within noise | 13.5 |
| 6 | restarts=8 start_temperature=1.0 | 3/3 | 3/3 | 86.81 | 0.32 | 86.5–87.1 | -0.16 ± 0.43 | -0.16 (sd 0.50; 1/3 ahead) | within noise | 8.5 |
| 7 | start_temperature=0.25 | 3/3 | 3/3 | 86.80 | 0.54 | 86.2–87.1 | -0.17 ± 0.50 | -0.17 (sd 0.20; 0/3 ahead) | within noise | 12.3 |
| 8 | restarts=8 start_temperature=0.25 | 3/3 | 3/3 | 86.66 | 0.31 | 86.3–86.9 | -0.31 ± 0.43 | -0.31 (sd 0.85; 1/3 ahead) | within noise | 9.4 |
| 9 | restarts=8 | 3/3 | 3/3 | 86.61 | 0.34 | 86.3–87.0 | -0.36 ± 0.44 | -0.36 (sd 0.62; 1/3 ahead) | within noise | 9.4 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### End temperature x operator base weights

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 5/5 | 5/5 | 86.45 | 1.27 | 84.4–87.8 | +0.21 ± 0.64 | +0.21 (sd 0.86; 2/5 ahead) | within noise | 0.8 |
| 2 | end_temperature=0.02 operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 5/5 | 5/5 | 86.39 | 1.13 | 84.9–87.8 | +0.15 ± 0.59 | +0.15 (sd 0.89; 3/5 ahead) | within noise | 0.6 |
| 3 | end_temperature=0.1 operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 5/5 | 5/5 | 86.31 | 1.25 | 84.4–87.7 | +0.08 ± 0.63 | +0.08 (sd 0.90; 2/5 ahead) | within noise | 0.8 |
| 4 | defaults **(default)** | 5/5 | 5/5 | 86.24 | 0.67 | 85.1–86.8 | – | – | – | 1.1 |
| 5 | operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 5/5 | 5/5 | 86.18 | 1.47 | 83.9–87.8 | -0.05 ± 0.72 | -0.05 (sd 1.06; 3/5 ahead) | within noise | 0.7 |
| 6 | end_temperature=0.1 | 5/5 | 5/5 | 86.18 | 0.67 | 85.1–86.8 | -0.06 ± 0.42 | -0.06 (sd 0.08; 0/5 ahead) | within noise | 0.7 |
| 7 | end_temperature=0.1 operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 5/5 | 5/5 | 86.13 | 1.45 | 83.9–87.8 | -0.11 ± 0.71 | -0.11 (sd 1.04; 3/5 ahead) | within noise | 0.7 |
| 8 | end_temperature=0.02 | 5/5 | 5/5 | 86.07 | 0.85 | 84.7–86.8 | -0.17 ± 0.48 | -0.17 (sd 0.24; 1/5 ahead) | within noise | 0.7 |
| 9 | end_temperature=0.02 operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 5/5 | 5/5 | 85.94 | 1.15 | 83.9–86.7 | -0.30 ± 0.60 | -0.30 (sd 0.61; 2/5 ahead) | within noise | 0.7 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.1 operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 3/3 | 3/3 | 87.12 | 0.09 | 87.0–87.2 | +0.15 ± 0.40 | +0.15 (sd 0.60; 2/3 ahead) | within noise | 8.6 |
| 2 | end_temperature=0.02 operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 3/3 | 3/3 | 87.11 | 0.25 | 86.8–87.3 | +0.14 ± 0.42 | +0.14 (sd 0.43; 2/3 ahead) | within noise | 8.3 |
| 3 | operator_base_weights=[0.55,0.2,0.15,0.1,0.0,0.0] | 3/3 | 3/3 | 87.11 | 0.25 | 86.8–87.3 | +0.14 ± 0.42 | +0.14 (sd 0.43; 2/3 ahead) | within noise | 8.8 |
| 4 | end_temperature=0.02 | 3/3 | 3/3 | 87.10 | 0.47 | 86.6–87.5 | +0.13 ± 0.48 | +0.13 (sd 0.22; 2/3 ahead) | within noise | 8.8 |
| 5 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 3/3 | 3/3 | 87.06 | 0.28 | 86.7–87.3 | +0.09 ± 0.43 | +0.09 (sd 0.46; 2/3 ahead) | within noise | 9.1 |
| 6 | end_temperature=0.1 operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 3/3 | 3/3 | 87.02 | 0.21 | 86.9–87.3 | +0.05 ± 0.41 | +0.05 (sd 0.61; 2/3 ahead) | within noise | 9.5 |
| 7 | defaults **(default)** | 3/3 | 3/3 | 86.97 | 0.68 | 86.2–87.5 | – | – | – | 14.3 |
| 8 | end_temperature=0.02 operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 3/3 | 3/3 | 86.92 | 0.60 | 86.2–87.3 | -0.05 ± 0.52 | -0.05 (sd 0.16; 2/3 ahead) | within noise | 9.5 |
| 9 | end_temperature=0.1 | 3/3 | 3/3 | 86.81 | 0.52 | 86.2–87.2 | -0.16 ± 0.50 | -0.16 (sd 0.28; 0/3 ahead) | within noise | 9.4 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Random draw share x partial-move weights

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=0.25 | 5/5 | 5/5 | 87.04 | 0.63 | 86.4–87.8 | +0.80 ± 0.41 | +0.80 (sd 1.18; 3/5 ahead) | within noise | 0.8 |
| 2 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=0.0 | 5/5 | 5/5 | 86.68 | 0.61 | 86.0–87.5 | +0.44 ± 0.41 | +0.44 (sd 1.21; 2/5 ahead) | within noise | 0.9 |
| 3 | random_draw_share=0.0 | 5/5 | 5/5 | 86.50 | 0.21 | 86.2–86.8 | +0.27 ± 0.32 | +0.27 (sd 0.51; 2/5 ahead) | within noise | 0.9 |
| 4 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 5/5 | 5/5 | 86.45 | 1.27 | 84.4–87.8 | +0.21 ± 0.64 | +0.21 (sd 0.86; 2/5 ahead) | within noise | 0.8 |
| 5 | defaults **(default)** | 5/5 | 5/5 | 86.24 | 0.67 | 85.1–86.8 | – | – | – | 1.1 |
| 6 | random_draw_share=1.0 | 5/5 | 5/5 | 86.16 | 0.80 | 85.1–86.8 | -0.08 ± 0.47 | -0.08 (sd 0.46; 2/5 ahead) | within noise | 0.8 |
| 7 | random_draw_share=0.25 | 5/5 | 5/5 | 86.05 | 0.62 | 85.1–86.8 | -0.19 ± 0.41 | -0.19 (sd 0.98; 1/5 ahead) | within noise | 0.8 |
| 8 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=1.0 | 5/5 | 5/5 | 86.00 | 1.22 | 84.4–87.8 | -0.24 ± 0.63 | -0.24 (sd 0.95; 1/5 ahead) | within noise | 0.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=1.0 | 3/3 | 3/3 | 87.74 | 0.44 | 87.2–88.0 | +0.77 ± 0.47 | +0.77 (sd 0.30; 3/3 ahead) | within noise | 9.7 |
| 2 | random_draw_share=1.0 | 3/3 | 3/3 | 87.30 | 0.20 | 87.2–87.5 | +0.33 ± 0.41 | +0.33 (sd 0.53; 2/3 ahead) | within noise | 9.1 |
| 3 | random_draw_share=0.25 | 3/3 | 3/3 | 87.11 | 0.46 | 86.6–87.5 | +0.14 ± 0.47 | +0.14 (sd 0.24; 1/3 ahead) | within noise | 9.2 |
| 4 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] | 3/3 | 3/3 | 87.06 | 0.28 | 86.7–87.3 | +0.09 ± 0.43 | +0.09 (sd 0.46; 2/3 ahead) | within noise | 9.1 |
| 5 | random_draw_share=0.0 | 3/3 | 3/3 | 87.01 | 0.34 | 86.6–87.2 | +0.04 ± 0.44 | +0.04 (sd 0.35; 1/3 ahead) | within noise | 9.0 |
| 6 | defaults **(default)** | 3/3 | 3/3 | 86.97 | 0.68 | 86.2–87.5 | – | – | – | 14.3 |
| 7 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=0.25 | 3/3 | 3/3 | 86.90 | 0.42 | 86.4–87.3 | -0.07 ± 0.46 | -0.07 (sd 0.44; 2/3 ahead) | within noise | 9.7 |
| 8 | operator_base_weights=[0.34,0.12,0.1,0.06,0.22,0.16] random_draw_share=0.0 | 3/3 | 3/3 | 86.87 | 0.44 | 86.4–87.3 | -0.10 ± 0.47 | -0.10 (sd 0.42; 2/3 ahead) | within noise | 9.3 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
