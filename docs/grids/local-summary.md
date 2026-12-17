### Restarts x start temperature

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | start_temperature=0.25 | 5/5 | 5/5 | 86.37 | 1.02 | 84.6–87.2 | +0.11 ± 0.75 | +0.11 (sd 0.38; 2/5 ahead) | within noise | 0.9 |
| 2 | restarts=2 start_temperature=1.0 | 5/5 | 5/5 | 86.33 | 0.76 | 85.0–86.9 | +0.06 ± 0.69 | +0.06 (sd 0.72; 2/5 ahead) | within noise | 0.8 |
| 3 | restarts=8 start_temperature=1.0 | 5/5 | 5/5 | 86.31 | 0.80 | 85.0–87.1 | +0.05 ± 0.70 | +0.05 (sd 0.68; 2/5 ahead) | within noise | 0.9 |
| 4 | defaults **(default)** | 5/5 | 5/5 | 86.26 | 1.34 | 83.9–87.2 | – | – | – | 0.8 |
| 5 | start_temperature=1.0 | 5/5 | 5/5 | 86.19 | 1.12 | 84.5–87.5 | -0.07 ± 0.78 | -0.07 (sd 0.93; 3/5 ahead) | within noise | 0.8 |
| 6 | restarts=8 | 5/5 | 5/5 | 86.19 | 0.90 | 84.6–86.7 | -0.08 ± 0.72 | -0.08 (sd 0.54; 2/5 ahead) | within noise | 0.8 |
| 7 | restarts=8 start_temperature=0.25 | 5/5 | 5/5 | 86.15 | 1.28 | 83.9–86.9 | -0.11 ± 0.83 | -0.11 (sd 0.22; 1/5 ahead) | within noise | 0.9 |
| 8 | restarts=2 start_temperature=0.25 | 5/5 | 5/5 | 86.02 | 0.96 | 85.0–87.0 | -0.25 ± 0.74 | -0.25 (sd 1.16; 2/5 ahead) | within noise | 0.8 |
| 9 | restarts=2 | 5/5 | 5/5 | 85.95 | 0.88 | 85.0–87.2 | -0.31 ± 0.72 | -0.31 (sd 1.21; 2/5 ahead) | within noise | 0.8 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | restarts=2 start_temperature=0.25 | 3/3 | 3/3 | 87.32 | 0.75 | 86.5–88.0 | +0.16 ± 0.60 | +0.16 (sd 0.04; 3/3 ahead) | within noise | 9.3 |
| 2 | defaults **(default)** | 3/3 | 3/3 | 87.16 | 0.71 | 86.4–87.8 | – | – | – | 9.2 |
| 3 | restarts=8 start_temperature=1.0 | 3/3 | 3/3 | 87.06 | 0.15 | 86.9–87.2 | -0.10 ± 0.42 | -0.10 (sd 0.65; 1/3 ahead) | within noise | 9.5 |
| 4 | start_temperature=0.25 | 3/3 | 3/3 | 86.99 | 0.93 | 85.9–87.7 | -0.17 ± 0.68 | -0.17 (sd 0.25; 1/3 ahead) | within noise | 9.4 |
| 5 | restarts=2 | 3/3 | 3/3 | 86.97 | 0.49 | 86.5–87.5 | -0.19 ± 0.50 | -0.19 (sd 0.25; 1/3 ahead) | within noise | 9.0 |
| 6 | restarts=8 | 3/3 | 3/3 | 86.95 | 0.27 | 86.7–87.2 | -0.21 ± 0.44 | -0.21 (sd 0.46; 1/3 ahead) | within noise | 9.0 |
| 7 | start_temperature=1.0 | 3/3 | 3/3 | 86.92 | 0.43 | 86.5–87.4 | -0.24 ± 0.48 | -0.24 (sd 0.62; 2/3 ahead) | within noise | 9.2 |
| 8 | restarts=8 start_temperature=0.25 | 3/3 | 3/3 | 86.92 | 0.21 | 86.7–87.0 | -0.24 ± 0.43 | -0.24 (sd 0.78; 1/3 ahead) | within noise | 9.2 |
| 9 | restarts=2 start_temperature=1.0 | 3/3 | 3/3 | 86.91 | 0.76 | 86.2–87.7 | -0.25 ± 0.60 | -0.25 (sd 0.65; 1/3 ahead) | within noise | 9.5 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### End temperature x operator base weights

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.02 operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 5/5 | 5/5 | 87.34 | 0.57 | 86.7–88.1 | +1.07 ± 0.65 | +1.07 (sd 1.50; 4/5 ahead) | within noise | 1.0 |
| 2 | operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 5/5 | 5/5 | 87.26 | 0.69 | 86.3–88.1 | +1.00 ± 0.67 | +1.00 (sd 1.60; 4/5 ahead) | within noise | 1.0 |
| 3 | end_temperature=0.1 operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 5/5 | 5/5 | 87.03 | 0.68 | 86.4–88.1 | +0.77 ± 0.67 | +0.77 (sd 1.33; 4/5 ahead) | within noise | 1.0 |
| 4 | end_temperature=0.02 operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 5/5 | 5/5 | 86.37 | 1.32 | 84.3–87.8 | +0.11 ± 0.84 | +0.11 (sd 0.49; 3/5 ahead) | within noise | 0.8 |
| 5 | end_temperature=0.1 operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 5/5 | 5/5 | 86.34 | 1.30 | 84.3–87.8 | +0.08 ± 0.84 | +0.08 (sd 0.48; 3/5 ahead) | within noise | 0.8 |
| 6 | defaults **(default)** | 5/5 | 5/5 | 86.26 | 1.34 | 83.9–87.2 | – | – | – | 0.8 |
| 7 | end_temperature=0.02 operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 5/5 | 5/5 | 86.24 | 1.13 | 84.3–87.2 | -0.02 ± 0.78 | -0.02 (sd 0.32; 2/5 ahead) | within noise | 1.0 |
| 8 | end temperature 0.1 (end_temperature=0.1) | 5/5 | 5/5 | 86.24 | 0.96 | 84.7–87.0 | -0.02 ± 0.74 | -0.02 (sd 0.75; 2/5 ahead) | within noise | 0.8 |
| 9 | end temperature 0.02 (end_temperature=0.02) | 5/5 | 5/5 | 86.19 | 1.30 | 83.9–87.0 | -0.07 ± 0.83 | -0.07 (sd 0.15; 0/5 ahead) | within noise | 0.9 |
| 10 | operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 5/5 | 5/5 | 86.17 | 1.12 | 84.3–87.1 | -0.09 ± 0.78 | -0.09 (sd 0.38; 1/5 ahead) | within noise | 0.8 |
| 11 | end_temperature=0.1 operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 5/5 | 5/5 | 85.82 | 0.95 | 84.6–86.8 | -0.44 ± 0.73 | -0.44 (sd 0.94; 1/5 ahead) | within noise | 0.9 |
| 12 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 5/5 | 5/5 | 85.70 | 0.93 | 84.3–86.7 | -0.56 ± 0.73 | -0.56 (sd 0.75; 1/5 ahead) | within noise | 0.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | end_temperature=0.1 operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 3/3 | 3/3 | 87.40 | 0.74 | 86.6–87.9 | +0.25 ± 0.59 | +0.25 (sd 0.38; 2/3 ahead) | within noise | 21.1 |
| 2 | end temperature 0.1 (end_temperature=0.1) | 3/3 | 3/3 | 87.16 | 0.68 | 86.4–87.6 | +0.00 ± 0.57 | +0.00 (sd 0.34; 1/3 ahead) | within noise | 9.2 |
| 3 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 3/3 | 3/3 | 87.16 | 0.90 | 86.1–87.7 | +0.00 ± 0.66 | +0.00 (sd 0.32; 1/3 ahead) | within noise | 11.9 |
| 4 | defaults **(default)** | 3/3 | 3/3 | 87.16 | 0.71 | 86.4–87.8 | – | – | – | 9.2 |
| 5 | end_temperature=0.02 operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 3/3 | 3/3 | 87.04 | 0.81 | 86.1–87.7 | -0.12 ± 0.62 | -0.12 (sd 0.43; 1/3 ahead) | within noise | 10.2 |
| 6 | operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 3/3 | 3/3 | 87.01 | 0.40 | 86.6–87.4 | -0.15 ± 0.47 | -0.15 (sd 0.68; 1/3 ahead) | within noise | 13.1 |
| 7 | end_temperature=0.1 operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 3/3 | 3/3 | 87.01 | 0.40 | 86.6–87.4 | -0.15 ± 0.47 | -0.15 (sd 0.68; 1/3 ahead) | within noise | 16.7 |
| 8 | end temperature 0.02 (end_temperature=0.02) | 3/3 | 3/3 | 86.91 | 0.45 | 86.4–87.2 | -0.25 ± 0.49 | -0.25 (sd 0.32; 0/3 ahead) | within noise | 9.3 |
| 9 | end_temperature=0.02 operator_base_weights=[0.61,0.22,0.17,0.0,0.0,0.0] | 3/3 | 3/3 | 86.88 | 0.23 | 86.6–87.0 | -0.28 ± 0.43 | -0.28 (sd 0.78; 1/3 ahead) | within noise | 9.0 |
| 10 | operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 3/3 | 3/3 | 86.69 | 0.61 | 86.1–87.3 | -0.47 ± 0.54 | -0.47 (sd 0.16; 0/3 ahead) | within noise | 17.3 |
| 11 | end_temperature=0.02 operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 3/3 | 3/3 | 86.64 | 0.46 | 86.2–87.1 | -0.52 ± 0.49 | -0.52 (sd 0.27; 0/3 ahead) | within noise | 14.7 |
| 12 | end_temperature=0.1 operator_base_weights=[0.44,0.16,0.12,0.08,0.12,0.08] | 3/3 | 3/3 | 86.61 | 0.60 | 86.0–87.2 | -0.55 ± 0.54 | -0.55 (sd 0.12; 0/3 ahead) | within noise | 15.5 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Random draw share x partial-move weights

#### small / local / 4000 iter (5 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | draw share 0.25 (random_draw_share=0.25) | 5/5 | 5/5 | 86.79 | 0.31 | 86.4–87.2 | +0.53 ± 0.61 | +0.53 (sd 1.18; 1/5 ahead) | within noise | 1.8 |
| 2 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=0.0 | 5/5 | 5/5 | 86.52 | 0.38 | 86.2–87.1 | +0.26 ± 0.62 | +0.26 (sd 1.67; 1/5 ahead) | within noise | 1.9 |
| 3 | draw share 0 (random_draw_share=0.0) | 5/5 | 5/5 | 86.28 | 0.66 | 85.3–87.0 | +0.02 ± 0.67 | +0.02 (sd 1.61; 1/5 ahead) | within noise | 1.8 |
| 4 | defaults **(default)** | 5/5 | 5/5 | 86.26 | 1.34 | 83.9–87.2 | – | – | – | 0.8 |
| 5 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=0.25 | 5/5 | 5/5 | 86.15 | 0.41 | 85.7–86.7 | -0.11 ± 0.63 | -0.11 (sd 1.38; 1/5 ahead) | within noise | 1.5 |
| 6 | draw share 1 (random_draw_share=1.0) | 5/5 | 5/5 | 86.02 | 1.25 | 84.0–87.2 | -0.24 ± 0.82 | -0.24 (sd 0.50; 1/5 ahead) | within noise | 1.9 |
| 7 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=1.0 | 5/5 | 5/5 | 85.84 | 0.94 | 84.3–86.6 | -0.42 ± 0.73 | -0.42 (sd 0.77; 2/5 ahead) | within noise | 2.0 |
| 8 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 5/5 | 5/5 | 85.70 | 0.93 | 84.3–86.7 | -0.56 ± 0.73 | -0.56 (sd 0.75; 1/5 ahead) | within noise | 0.9 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 20000 iter (3 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | draw share 0 (random_draw_share=0.0) | 3/3 | 3/3 | 87.80 | 0.21 | 87.6–88.0 | +0.64 ± 0.43 | +0.64 (sd 0.60; 2/3 ahead) | within noise | 18.7 |
| 2 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=0.0 | 3/3 | 3/3 | 87.54 | 0.29 | 87.2–87.7 | +0.38 ± 0.44 | +0.38 (sd 0.80; 1/3 ahead) | within noise | 10.0 |
| 3 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=1.0 | 3/3 | 3/3 | 87.38 | 1.00 | 86.3–88.2 | +0.23 ± 0.71 | +0.23 (sd 0.29; 2/3 ahead) | within noise | 10.1 |
| 4 | draw share 0.25 (random_draw_share=0.25) | 3/3 | 3/3 | 87.26 | 0.55 | 86.7–87.8 | +0.11 ± 0.52 | +0.11 (sd 0.18; 1/3 ahead) | within noise | 18.3 |
| 5 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] random_draw_share=0.25 | 3/3 | 3/3 | 87.16 | 0.90 | 86.1–87.7 | +0.00 ± 0.66 | +0.00 (sd 0.32; 1/3 ahead) | within noise | 10.4 |
| 6 | operator_base_weights=[0.38,0.13,0.1,0.0,0.22,0.17] | 3/3 | 3/3 | 87.16 | 0.90 | 86.1–87.7 | +0.00 ± 0.66 | +0.00 (sd 0.32; 1/3 ahead) | within noise | 11.9 |
| 7 | defaults **(default)** | 3/3 | 3/3 | 87.16 | 0.71 | 86.4–87.8 | – | – | – | 9.2 |
| 8 | draw share 1 (random_draw_share=1.0) | 3/3 | 3/3 | 87.07 | 0.13 | 86.9–87.2 | -0.09 ± 0.42 | -0.09 (sd 0.81; 1/3 ahead) | within noise | 10.0 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
