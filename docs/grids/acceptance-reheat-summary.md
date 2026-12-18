<!-- Measured at d8d489c, when `reheat`, `reheat_idle_share` and `reheat_temperature_share` were
settings. The code was removed afterwards (#126), so this table is not regenerated; check out
d8d489c and run `python scripts/grid_search.py --spec <the spec below>` to reproduce it. The spec was:
  solver: local; params: reheat [true], reheat_idle_share [0.1, 0.2, 0.4], reheat_temperature_share [0.25, 0.5];
  runs: small 4000 it, 2026 15000 it, 2026 60000 it, seeds 1-8. -->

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

