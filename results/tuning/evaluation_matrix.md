# FleetKit Hyperparameter Tuning & Evaluation Matrix

- **Selected Winner:** `low_deadhead_tight` (`weighted_J = 3.839`, `train_J = 4.053`, `val_J = 3.442`)

## Stage 2: Full Train + Validation Evaluation Matrix

| Candidate | Train J | Val J | Weighted J | Gap (%) | Deadhead (%) | Spares p95 | Broken (%) | Util (%) | Solve (s) | Annual Cost (USD) | CO2 (kg/d) | Pareto |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `low_deadhead_tight` | 4.053 | 3.442 | **3.839** | 7.53% | 7.12% | 2.00 | 2.14% | 96.1% | 16.65s | $44,168,402 | 23951.1 | YES |
| `deep_lns_18s` | 4.080 | 3.450 | **3.860** | 7.53% | 7.34% | 2.00 | 1.91% | 96.3% | 17.40s | $44,218,907 | 24021.8 | no |
| `current_tuned` | 4.176 | 3.443 | **3.919** | 7.77% | 7.11% | 2.00 | 2.12% | 95.9% | 14.46s | $44,260,418 | 23971.6 | YES |

## Stage 1: Train Screening Summary (Madison Wk/Sat/Sun)

| Candidate | Train J | Total Vehicles | Mean Gap (%) | Mean Deadhead (%) | Mean Spares p95 | Mean Solve (s) | Legal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `low_deadhead_tight` | 4.053 | 306 | 7.69% | 8.01% | 2.00 | 12.58s | True |
| `deep_lns_18s` | 4.081 | 306 | 7.69% | 8.30% | 2.00 | 13.12s | True |
| `robust_slack_plus` | 4.099 | 306 | 7.69% | 8.47% | 2.00 | 14.46s | True |
| `cross_peak_focus` | 4.145 | 307 | 7.92% | 8.38% | 1.67 | 11.83s | True |
| `fast_balanced_14s` | 4.170 | 307 | 7.92% | 8.26% | 2.00 | 11.58s | True |
| `current_tuned` | 4.176 | 307 | 8.00% | 7.99% | 2.00 | 15.29s | True |
