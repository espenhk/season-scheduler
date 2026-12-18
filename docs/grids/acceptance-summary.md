### Late acceptance and step counting

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.05 | 1.07 | 83.9–87.2 | – | – | – | 0.9 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.92 | 0.90 | 84.2–86.9 | -0.13 ± 0.50 | -0.13 (sd 0.60; 2/8 ahead) | within noise | 1.0 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 85.51 | 0.77 | 83.9–86.2 | -0.54 ± 0.47 | -0.54 (sd 0.94; 2/8 ahead) | within noise | 1.0 |
| 4 | acceptance="step_counting" | 8/8 | 8/8 | 84.86 | 1.01 | 82.6–85.6 | -1.20 ± 0.52 | -1.20 (sd 1.01; 1/8 ahead) | worse | 1.1 |
| 5 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 84.81 | 0.88 | 83.0–85.6 | -1.24 ± 0.49 | -1.24 (sd 1.03; 1/8 ahead) | worse | 1.0 |
| 6 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 84.73 | 1.01 | 82.4–85.6 | -1.32 ± 0.52 | -1.32 (sd 1.07; 1/8 ahead) | worse | 1.1 |
| 7 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 84.67 | 1.08 | 82.2–85.5 | -1.38 ± 0.54 | -1.38 (sd 1.11; 1/8 ahead) | worse | 1.2 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 84.67 | 1.08 | 82.2–85.5 | -1.38 ± 0.54 | -1.38 (sd 1.11; 1/8 ahead) | worse | 1.1 |
| 9 | acceptance="late_acceptance" | 8/8 | 8/8 | 84.53 | 1.05 | 82.3–85.5 | -1.52 ± 0.53 | -1.52 (sd 1.16; 1/8 ahead) | worse | 1.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.92 | 0.40 | 86.2–87.5 | – | – | – | 9.2 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.39 | 0.25 | 85.1–85.7 | -1.53 ± 0.17 | -1.53 (sd 0.36; 0/8 ahead) | worse | 8.0 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 84.34 | 0.49 | 83.4–84.9 | -2.58 ± 0.22 | -2.58 (sd 0.50; 0/8 ahead) | worse | 8.5 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 83.72 | 0.62 | 83.1–84.8 | -3.20 ± 0.26 | -3.20 (sd 0.53; 0/8 ahead) | worse | 8.2 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 82.79 | 0.66 | 81.8–83.6 | -4.13 ± 0.27 | -4.13 (sd 0.59; 0/8 ahead) | worse | 8.8 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 82.55 | 0.71 | 81.5–83.6 | -4.37 ± 0.29 | -4.37 (sd 0.65; 0/8 ahead) | worse | 9.0 |
| 7 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.50 | 0.68 | 81.3–83.3 | -4.43 ± 0.28 | -4.43 (sd 0.61; 0/8 ahead) | worse | 9.3 |
| 8 | acceptance="late_acceptance" | 8/8 | 8/8 | 82.43 | 0.89 | 81.1–83.7 | -4.49 ± 0.35 | -4.49 (sd 0.84; 0/8 ahead) | worse | 9.2 |
| 9 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.41 | 0.74 | 81.3–83.3 | -4.51 ± 0.30 | -4.51 (sd 0.72; 0/8 ahead) | worse | 9.7 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 88.05 | 0.15 | 87.8–88.2 | – | – | – | 33.9 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.33 | 0.47 | 86.5–88.0 | -0.71 ± 0.17 | -0.71 (sd 0.42; 0/8 ahead) | worse | 32.4 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 86.53 | 0.58 | 85.8–87.3 | -1.51 ± 0.21 | -1.51 (sd 0.59; 0/8 ahead) | worse | 28.2 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.35 | 0.59 | 85.7–87.2 | -1.70 ± 0.22 | -1.70 (sd 0.50; 0/8 ahead) | worse | 38.3 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 84.98 | 0.51 | 84.3–85.5 | -3.07 ± 0.19 | -3.07 (sd 0.40; 0/8 ahead) | worse | 43.7 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 83.95 | 0.59 | 83.1–84.9 | -4.10 ± 0.22 | -4.10 (sd 0.50; 0/8 ahead) | worse | 31.1 |
| 7 | acceptance="late_acceptance" | 8/8 | 8/8 | 83.15 | 0.65 | 82.3–84.1 | -4.90 ± 0.24 | -4.90 (sd 0.54; 0/8 ahead) | worse | 77.6 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.60 | 0.69 | 81.7–83.6 | -5.44 ± 0.25 | -5.44 (sd 0.59; 0/8 ahead) | worse | 42.8 |
| 9 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.49 | 0.85 | 81.0–83.6 | -5.56 ± 0.31 | -5.56 (sd 0.75; 0/8 ahead) | worse | 68.0 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.

### Late acceptance and step counting, 30 s

#### 2026 / local / 30 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ vs default | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 88.00 | 0.25 | 87.6–88.4 | – | – | – | 30.3 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.36 | 0.57 | 86.5–88.4 | -0.64 ± 0.22 | -0.64 (sd 0.48; 1/8 ahead) | worse | 30.3 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 86.66 | 0.57 | 85.8–87.3 | -1.34 ± 0.22 | -1.34 (sd 0.54; 0/8 ahead) | worse | 30.2 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.53 | 0.51 | 85.9–87.2 | -1.47 ± 0.20 | -1.47 (sd 0.40; 0/8 ahead) | worse | 30.2 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 85.45 | 0.56 | 84.7–86.1 | -2.55 ± 0.22 | -2.55 (sd 0.43; 0/8 ahead) | worse | 30.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired column (the mean, over the seeds both cells finished, of the cell's points minus the default's) is shown for information; the verdict uses the unpaired difference.
