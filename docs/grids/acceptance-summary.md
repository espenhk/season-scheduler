### Late acceptance and step counting

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | – | – | – | – | 1.4 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.78 | 0.73 | 84.7–86.8 | -0.38 ± 0.32 | -0.38 ± 0.11 | 1/8 | within noise | 0.8 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 85.24 | 0.75 | 84.2–86.1 | -0.92 ± 0.32 | -0.92 ± 0.15 | 0/8 | worse | 0.9 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 84.84 | 0.98 | 83.1–86.4 | -1.32 ± 0.39 | -1.32 ± 0.24 | 0/8 | worse | 1.9 |
| 5 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 84.60 | 1.27 | 82.2–86.4 | -1.57 ± 0.48 | -1.57 ± 0.35 | 0/8 | worse | 2.0 |
| 6 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 84.60 | 1.27 | 82.2–86.4 | -1.57 ± 0.48 | -1.57 ± 0.35 | 0/8 | worse | 2.0 |
| 7 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 84.59 | 1.16 | 82.6–86.4 | -1.58 ± 0.45 | -1.58 ± 0.30 | 0/8 | worse | 1.0 |
| 8 | acceptance="late_acceptance" | 8/8 | 8/8 | 84.56 | 1.33 | 82.0–86.4 | -1.60 ± 0.50 | -1.60 ± 0.38 | 0/8 | worse | 1.6 |
| 9 | acceptance="step_counting" | 8/8 | 8/8 | 84.52 | 1.30 | 82.0–86.4 | -1.64 ± 0.50 | -1.64 ± 0.37 | 0/8 | worse | 2.0 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | – | – | – | – | 14.3 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 85.51 | 0.21 | 85.2–85.8 | -1.26 ± 0.16 | -1.26 ± 0.19 | 0/8 | worse | 7.9 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 84.37 | 0.53 | 83.6–85.3 | -2.40 ± 0.23 | -2.40 ± 0.22 | 0/8 | worse | 7.8 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 83.51 | 0.79 | 82.2–84.5 | -3.26 ± 0.31 | -3.26 ± 0.25 | 0/8 | worse | 18.9 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 82.79 | 0.73 | 81.7–83.6 | -3.98 ± 0.29 | -3.98 ± 0.22 | 0/8 | worse | 15.5 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 82.55 | 0.77 | 81.8–83.6 | -4.22 ± 0.31 | -4.22 ± 0.26 | 0/8 | worse | 13.7 |
| 7 | acceptance="late_acceptance" | 8/8 | 8/8 | 82.31 | 0.81 | 81.1–83.4 | -4.46 ± 0.32 | -4.46 ± 0.25 | 0/8 | worse | 16.8 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.25 | 0.74 | 81.1–83.2 | -4.52 ± 0.30 | -4.52 ± 0.22 | 0/8 | worse | 8.7 |
| 9 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.24 | 0.73 | 81.1–83.2 | -4.53 ± 0.29 | -4.53 ± 0.21 | 0/8 | worse | 19.4 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.96 | 0.52 | 87.5–89.1 | – | – | – | – | 32.8 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.45 | 0.43 | 86.8–88.1 | -0.51 ± 0.24 | -0.51 ± 0.28 | 2/8 | worse | 29.1 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 86.56 | 0.47 | 85.6–87.0 | -1.40 ± 0.25 | -1.40 ± 0.16 | 0/8 | worse | 27.3 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.16 | 0.51 | 85.5–87.0 | -1.80 ± 0.26 | -1.80 ± 0.20 | 0/8 | worse | 36.0 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 85.07 | 0.51 | 84.3–85.6 | -2.89 ± 0.26 | -2.89 ± 0.15 | 0/8 | worse | 37.4 |
| 6 | acceptance="step_counting" | 8/8 | 8/8 | 84.24 | 0.59 | 83.3–85.0 | -3.72 ± 0.28 | -3.72 ± 0.18 | 0/8 | worse | 38.4 |
| 7 | acceptance="late_acceptance" | 8/8 | 8/8 | 83.12 | 0.69 | 82.2–84.1 | -4.84 ± 0.30 | -4.84 ± 0.21 | 0/8 | worse | 49.5 |
| 8 | acceptance="step_counting" history_length=1000 | 8/8 | 8/8 | 82.60 | 0.70 | 81.6–83.7 | -5.36 ± 0.31 | -5.36 ± 0.21 | 0/8 | worse | 35.6 |
| 9 | acceptance="late_acceptance" history_length=1000 | 8/8 | 8/8 | 82.53 | 0.86 | 81.2–83.7 | -5.43 ± 0.36 | -5.43 ± 0.24 | 0/8 | worse | 47.2 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

### Reheating

#### small / local / 4000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | – | – | – | – | 1.4 |
| 2 | reheat=true reheat_idle_share=0.1 reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 1.1 |
| 3 | reheat=true reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 1.1 |
| 4 | reheat=true reheat_idle_share=0.4 reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 1.2 |
| 5 | reheat=true reheat_idle_share=0.4 | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 1.1 |
| 6 | reheat=true | 8/8 | 8/8 | 86.16 | 0.52 | 85.1–86.8 | -0.01 ± 0.26 | -0.01 ± 0.01 | 0/8 | within noise | 1.1 |
| 7 | reheat=true reheat_idle_share=0.1 | 8/8 | 8/8 | 86.09 | 0.53 | 85.1–86.7 | -0.07 ± 0.26 | -0.07 ± 0.07 | 0/8 | within noise | 1.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

#### 2026 / local / 15000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | – | – | – | – | 14.3 |
| 2 | reheat=true reheat_idle_share=0.1 reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 8.9 |
| 3 | reheat=true reheat_idle_share=0.1 | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 9.6 |
| 4 | reheat=true reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 9.7 |
| 5 | reheat=true | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 10.0 |
| 6 | reheat=true reheat_idle_share=0.4 reheat_temperature_share=0.25 | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 9.5 |
| 7 | reheat=true reheat_idle_share=0.4 | 8/8 | 8/8 | 86.77 | 0.41 | 86.0–87.3 | +0.00 ± 0.20 | +0.00 ± 0.00 | 0/8 | within noise | 10.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

#### 2026 / local / 60000 iter (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 87.96 | 0.52 | 87.5–89.1 | – | – | – | – | 32.8 |
| 2 | reheat=true reheat_idle_share=0.4 reheat_temperature_share=0.25 | 8/8 | 8/8 | 87.96 | 0.52 | 87.5–89.1 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 28.2 |
| 3 | reheat=true reheat_idle_share=0.4 | 8/8 | 8/8 | 87.96 | 0.52 | 87.5–89.1 | +0.00 ± 0.26 | +0.00 ± 0.00 | 0/8 | within noise | 26.6 |
| 4 | reheat=true reheat_idle_share=0.1 reheat_temperature_share=0.25 | 8/8 | 8/8 | 87.93 | 0.55 | 87.4–89.1 | -0.04 ± 0.27 | -0.04 ± 0.04 | 0/8 | within noise | 39.7 |
| 5 | reheat=true reheat_temperature_share=0.25 | 8/8 | 8/8 | 87.93 | 0.55 | 87.4–89.1 | -0.04 ± 0.27 | -0.04 ± 0.04 | 0/8 | within noise | 34.0 |
| 6 | reheat=true reheat_idle_share=0.1 | 8/8 | 8/8 | 87.85 | 0.61 | 87.0–89.1 | -0.11 ± 0.28 | -0.11 ± 0.06 | 0/8 | within noise | 37.6 |
| 7 | reheat=true | 8/8 | 8/8 | 87.85 | 0.64 | 87.0–89.1 | -0.11 ± 0.29 | -0.11 ± 0.07 | 0/8 | within noise | 27.8 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.

### Late acceptance and step counting, 30 s

#### 2026 / local / 30 s (8 seeds per cell)

| Rank | Settings | Cells ok | Feasible | Best pts mean | sd | min–max | Δ vs default (± SE) | Paired Δ (± SE) | Seeds ahead | Verdict | Wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | defaults **(default)** | 8/8 | 8/8 | 88.00 | 0.56 | 87.2–89.1 | – | – | – | – | 30.3 |
| 2 | acceptance="step_counting" history_length=10 | 8/8 | 8/8 | 87.61 | 0.45 | 87.1–88.3 | -0.39 ± 0.26 | -0.39 ± 0.26 | 3/8 | within noise | 30.2 |
| 3 | acceptance="late_acceptance" history_length=10 | 8/8 | 8/8 | 87.00 | 0.42 | 86.2–87.6 | -1.00 ± 0.25 | -1.00 ± 0.17 | 0/8 | worse | 30.2 |
| 4 | acceptance="step_counting" history_length=50 | 8/8 | 8/8 | 86.68 | 0.47 | 86.2–87.5 | -1.31 ± 0.26 | -1.31 ± 0.26 | 0/8 | worse | 30.2 |
| 5 | acceptance="late_acceptance" history_length=50 | 8/8 | 8/8 | 85.67 | 0.51 | 85.0–86.3 | -2.33 ± 0.27 | -2.33 ± 0.17 | 0/8 | worse | 30.1 |

Beats the default: nothing (a cell counts as better only when its mean exceeds the default's by more than 2 standard errors of the difference and it is not less often feasible). The paired columns difference each seed against the default's run of the same seed.
