### Late acceptance and step counting

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.05 | 1.07 | 83.9–87.2 | – | – | – | 2.4 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.92 | 0.90 | 84.2–86.9 | -0.13 ± 0.50 | -0.13 (sd 0.60; 2/8 ahead) | within noise | 2.6 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 85.51 | 0.77 | 83.9–86.2 | -0.54 ± 0.47 | -0.54 (sd 0.94; 2/8 ahead) | within noise | 2.3 |
| 4 | acceptance="step_counting" | 8/8 | 8/8 | 84.86 | 1.01 | 82.6–85.6 | -1.20 ± 0.52 | -1.20 (sd 1.01; 1/8 ahead) | worse | 2.9 |
| 5 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 84.81 | 0.88 | 83.0–85.6 | -1.24 ± 0.49 | -1.24 (sd 1.03; 1/8 ahead) | worse | 2.7 |
| 6 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 84.73 | 1.01 | 82.4–85.6 | -1.32 ± 0.52 | -1.32 (sd 1.07; 1/8 ahead) | worse | 2.8 |
| 7 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 84.67 | 1.08 | 82.2–85.5 | -1.38 ± 0.54 | -1.38 (sd 1.11; 1/8 ahead) | worse | 2.8 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 84.67 | 1.08 | 82.2–85.5 | -1.38 ± 0.54 | -1.38 (sd 1.11; 1/8 ahead) | worse | 2.9 |
| 9 | acceptance="late_acceptance" | 8/8 | 8/8 | 84.53 | 1.05 | 82.3–85.5 | -1.52 ± 0.53 | -1.52 (sd 1.16; 1/8 ahead) | worse | 3.0 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.83 | 0.64 | 85.6–87.4 | – | – | – | 21.6 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.70 | 0.40 | 85.1–86.2 | -1.13 ± 0.27 | -1.13 (sd 0.55; 0/8 ahead) | worse | 16.5 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 84.55 | 0.46 | 83.7–85.2 | -2.29 ± 0.28 | -2.29 (sd 0.54; 0/8 ahead) | worse | 20.6 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 83.88 | 0.44 | 83.3–84.5 | -2.96 ± 0.27 | -2.96 (sd 0.59; 0/8 ahead) | worse | 17.4 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 82.96 | 0.65 | 82.0–83.8 | -3.88 ± 0.32 | -3.88 (sd 0.56; 0/8 ahead) | worse | 26.0 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 82.67 | 0.65 | 81.8–83.6 | -4.16 ± 0.32 | -4.16 (sd 0.64; 0/8 ahead) | worse | 18.4 |
| 7 | acceptance="late_acceptance" | 8/8 | 8/8 | 82.61 | 0.69 | 81.6–83.6 | -4.23 ± 0.33 | -4.23 (sd 0.61; 0/8 ahead) | worse | 24.2 |
| 8 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.58 | 0.71 | 81.5–83.6 | -4.26 ± 0.34 | -4.26 (sd 0.68; 0/8 ahead) | worse | 21.7 |
| 9 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.57 | 0.73 | 81.5–83.6 | -4.27 ± 0.34 | -4.27 (sd 0.71; 0/8 ahead) | worse | 19.7 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 88.14 | 0.50 | 87.4–88.8 | – | – | – | 67.7 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.78 | 0.41 | 87.1–88.4 | -0.36 ± 0.23 | -0.36 (sd 0.53; 3/8 ahead) | within noise | 38.0 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 86.77 | 0.70 | 85.5–87.4 | -1.37 ± 0.31 | -1.37 (sd 0.49; 0/8 ahead) | worse | 45.7 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.56 | 0.51 | 85.8–87.4 | -1.58 ± 0.25 | -1.58 (sd 0.60; 0/8 ahead) | worse | 36.5 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 85.39 | 0.60 | 84.6–86.5 | -2.75 ± 0.28 | -2.75 (sd 0.61; 0/8 ahead) | worse | 31.1 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 84.29 | 0.57 | 83.6–85.3 | -3.84 ± 0.27 | -3.84 (sd 0.71; 0/8 ahead) | worse | 62.3 |
| 7 | acceptance="late_acceptance" | 8/8 | 8/8 | 83.34 | 0.65 | 82.3–84.4 | -4.80 ± 0.29 | -4.80 (sd 0.71; 0/8 ahead) | worse | 38.9 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.77 | 0.87 | 81.7–84.0 | -5.36 ± 0.36 | -5.36 (sd 0.93; 0/8 ahead) | worse | 68.0 |
| 9 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.66 | 0.76 | 81.5–83.6 | -5.47 ± 0.32 | -5.47 (sd 0.84; 0/8 ahead) | worse | 39.5 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Late acceptance and step counting, 30 s

#### 2026 / local / 30 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.89 | 0.34 | 87.4–88.4 | – | – | – | 30.3 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.81 | 0.44 | 87.2–88.6 | -0.08 ± 0.20 | -0.08 (sd 0.41; 3/8 ahead) | within noise | 30.3 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 87.03 | 0.62 | 86.0–87.6 | -0.86 ± 0.25 | -0.86 (sd 0.42; 0/8 ahead) | worse | 30.2 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.61 | 0.47 | 86.0–87.4 | -1.28 ± 0.21 | -1.28 (sd 0.33; 0/8 ahead) | worse | 30.2 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 85.63 | 0.53 | 84.9–86.5 | -2.26 ± 0.22 | -2.26 (sd 0.37; 0/8 ahead) | worse | 30.2 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
