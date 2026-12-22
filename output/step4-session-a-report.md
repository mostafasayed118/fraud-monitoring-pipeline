# Step 4 session A report: signals and unified score

Scope of this session: destination-history features, three signals, one continuous rules score, baselines, and evaluation. The Power BI dashboard and findings memo are session B and are not done here.

## Method

- Features: `gold.feat_destination_history`, 6,362,348 rows, one per core transaction. Destination prior rows and amount and prior 24 hours (steps s-24 to s-1) use completed prior hours only; same-hour transactions never see each other. History counts every transaction type arriving at the destination. No balances and no labels in features.
- Amount percentile: empirical distribution per transaction type from training days 1-20 only, stored as a 1001-point quantile grid (0.1 percentile resolution) and reused for validation and test without refitting.
- Signals, TRANSFER and CASH_OUT only: amount at or above the frozen training p99 (TRANSFER 10,000,000, CASH_OUT 578,907.322); first-seen destination; night (hour 0-7) as a contextual modifier that adds only when the amount or first-seen signal is present. Night alone never fires.
- Score: 85 x (amount percentile / 100)^4 + 10 x first-seen + 5 x night modifier. Weights were tuned on validation days 21-25 only, at top 100 per day, over the grid w_first in 10/20/30/40 and w_night in 0/5/10 with w_amount as the remainder, then frozen in `gold.ref_rule_weights`. Test days 26-30 were evaluated once with the frozen weights and never tuned on. Training days 1-20 are in-sample.
- Baselines at the same budgets: amount_only (step 3 score) and random (deterministic hash, seed 42). Tie-break: score descending, amount descending, transaction_key ascending.

## Weight grid on validation (top 100 per day, 500 alerts)

| w_amount | w_first | w_night | Fraud caught | Precision |
|---:|---:|---:|---:|---:|
| 85 | 10 | 5 | 285 | 57.00% (frozen) |
| 80 | 10 | 10 | 274 | 54.80% |
| 90 | 10 | 0 | 266 | 53.20% |
| 70 | 20 | 10 | 212 | 42.40% |
| 50 | 40 | 10 | 180 | 36.00% |
| 60 | 30 | 10 | 175 | 35.00% |
| 55 | 40 | 5 | 170 | 34.00% |
| 75 | 20 | 5 | 168 | 33.60% |
| 65 | 30 | 5 | 168 | 33.60% |
| 80 | 20 | 0 | 163 | 32.60% |
| 70 | 30 | 0 | 163 | 32.60% |
| 60 | 40 | 0 | 163 | 32.60% |

## Evaluation by period and budget

### train days 1-20 (in-sample)

| Strategy | Budget/day | Alerts | Fraud caught | Fraud total | Precision | Recall | Fraud amount caught |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_only | 100 | 2,000 | 936 | 5,349 | 46.80% | 17.50% | 3,600,841,177 |
| random | 100 | 2,000 | 106 | 5,349 | 5.30% | 1.98% | 175,803,995 |
| rules_v1 | 100 | 2,000 | 793 | 5,349 | 39.65% | 14.83% | 3,254,674,909 |
| amount_only | 500 | 9,929 | 1,356 | 5,349 | 13.66% | 25.35% | 4,122,010,666 |
| random | 500 | 9,929 | 441 | 5,349 | 4.44% | 8.24% | 598,242,423 |
| rules_v1 | 500 | 9,929 | 1,483 | 5,349 | 14.94% | 27.72% | 4,833,298,559 |

### validation days 21-25

| Strategy | Budget/day | Alerts | Fraud caught | Fraud total | Precision | Recall | Fraud amount caught |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_only | 100 | 500 | 296 | 1,264 | 59.20% | 23.42% | 914,136,100 |
| random | 100 | 500 | 9 | 1,264 | 1.80% | 0.71% | 4,586,009 |
| rules_v1 | 100 | 500 | 285 | 1,264 | 57.00% | 22.55% | 1,066,622,287 |
| amount_only | 500 | 2,500 | 356 | 1,264 | 14.24% | 28.16% | 1,024,627,637 |
| random | 500 | 2,500 | 41 | 1,264 | 1.64% | 3.24% | 55,253,575 |
| rules_v1 | 500 | 2,500 | 426 | 1,264 | 17.04% | 33.70% | 1,323,980,722 |

### test days 26-30

| Strategy | Budget/day | Alerts | Fraud caught | Fraud total | Precision | Recall | Fraud amount caught |
|---|---:|---:|---:|---:|---:|---:|---:|
| amount_only | 100 | 500 | 328 | 1,328 | 65.60% | 24.70% | 1,394,166,194 |
| random | 100 | 500 | 20 | 1,328 | 4.00% | 1.51% | 38,433,679 |
| rules_v1 | 100 | 500 | 354 | 1,328 | 70.80% | 26.66% | 1,662,509,692 |
| amount_only | 500 | 2,500 | 430 | 1,328 | 17.20% | 32.38% | 1,654,164,086 |
| random | 500 | 2,500 | 107 | 1,328 | 4.28% | 8.06% | 219,125,776 |
| rules_v1 | 500 | 2,500 | 535 | 1,328 | 21.40% | 40.29% | 1,977,768,308 |

Reading the comparison honestly: rules_v1 beats amount_only at top 500 in every period and at top 100 on test, but trails amount_only at top 100 on train and validation. The first-seen and night terms help most once the budget is wide enough to reach beyond the largest amounts; at a tight budget the pure amount ranking is hard to beat on this simulation.

Fraud amount caught is the sum of caught fraud transaction amounts. It is not money saved: PaySim fraud transactions are cancelled inside the simulation.

## Signal validation

Coverage and capture are shares of eligible TRANSFER and CASH_OUT transactions and of eligible fraud in the period. Lift is signal precision divided by the eligible fraud rate.

| Period | Signal | Fired | Coverage | Fraud captured | Capture | Precision | Lift |
|---|---|---:|---:|---:|---:|---:|---:|
| train days 1-20 (in-sample) | amount p99 | 26,743 | 1.01% | 1,250 | 23.37% | 4.67% | 23.04 |
| train days 1-20 (in-sample) | first-seen destination | 400,680 | 15.20% | 3,389 | 63.36% | 0.85% | 4.17 |
| train days 1-20 (in-sample) | night modifier | 8,397 | 0.32% | 1,429 | 26.72% | 17.02% | 83.87 |
| validation days 21-25 | amount p99 | 686 | 0.76% | 308 | 24.37% | 44.90% | 32.18 |
| validation days 21-25 | first-seen destination | 14,098 | 15.56% | 788 | 62.34% | 5.59% | 4.01 |
| validation days 21-25 | night modifier | 444 | 0.49% | 351 | 27.77% | 79.05% | 56.67 |
| test days 26-30 | amount p99 | 584 | 1.35% | 330 | 24.85% | 56.51% | 18.41 |
| test days 26-30 | first-seen destination | 7,697 | 17.79% | 848 | 63.86% | 11.02% | 3.59 |
| test days 26-30 | night modifier | 547 | 1.26% | 363 | 27.33% | 66.36% | 21.63 |

| Period | Eligible | Fraud | Amount and first | Amount and night | First and night | Any signal |
|---|---:|---:|---:|---:|---:|---:|
| train days 1-20 (in-sample) | 2,636,255 | 5,349 | 4,343 | 545 | 8,012 | 423,080 |
| validation days 21-25 | 90,604 | 1,264 | 144 | 115 | 364 | 14,640 |
| test days 26-30 | 43,278 | 1,328 | 160 | 127 | 467 | 8,121 |

## Daily ceilings

The most any scorer can do each day: recall at top 100 is capped by the day fraud count, and precision at top 500 is capped the same way.

| Day | Transactions | Fraud | Eligible | Max recall at 100 | Max precision at 500 |
|---:|---:|---:|---:|---:|---:|
| 1 | 574,255 | 271 | 251,083 | 36.90% | 54.20% |
| 2 | 455,238 | 309 | 202,874 | 32.36% | 61.80% |
| 3 | 1,070 | 310 | 429 | 32.26% | 62.00% |
| 4 | 28,240 | 262 | 8,766 | 38.17% | 52.40% |
| 5 | 9,789 | 252 | 2,675 | 39.68% | 50.40% |
| 6 | 441,005 | 228 | 195,910 | 43.86% | 45.60% |
| 7 | 420,583 | 272 | 186,059 | 36.76% | 54.40% |
| 8 | 449,637 | 278 | 197,042 | 35.97% | 55.60% |
| 9 | 417,919 | 255 | 181,649 | 39.22% | 51.00% |
| 10 | 392,945 | 282 | 171,830 | 35.46% | 56.40% |
| 11 | 417,859 | 262 | 182,109 | 38.17% | 52.40% |
| 12 | 349,776 | 298 | 149,340 | 33.56% | 59.60% |
| 13 | 428,583 | 242 | 188,657 | 41.32% | 48.40% |
| 14 | 397,876 | 246 | 172,524 | 40.65% | 49.20% |
| 15 | 401,282 | 250 | 173,951 | 40.00% | 50.00% |
| 16 | 375,594 | 252 | 163,144 | 39.68% | 50.40% |
| 17 | 425,766 | 320 | 187,780 | 31.25% | 64.00% |
| 18 | 20,999 | 268 | 8,068 | 37.31% | 53.60% |
| 19 | 11,300 | 256 | 4,223 | 39.06% | 51.20% |
| 20 | 19,727 | 236 | 8,142 | 42.37% | 47.20% |
| 21 | 24,593 | 272 | 10,108 | 36.76% | 54.40% |
| 22 | 53,437 | 256 | 21,529 | 39.06% | 51.20% |
| 23 | 51,012 | 216 | 20,790 | 46.30% | 43.20% |
| 24 | 32,709 | 280 | 13,774 | 35.71% | 56.00% |
| 25 | 57,853 | 240 | 24,403 | 41.67% | 48.00% |
| 26 | 13,885 | 272 | 5,458 | 36.76% | 54.40% |
| 27 | 8,578 | 280 | 3,722 | 35.71% | 56.00% |
| 28 | 14,661 | 248 | 5,724 | 40.32% | 49.60% |
| 29 | 54,890 | 260 | 23,313 | 38.46% | 52.00% |
| 30 | 11,287 | 268 | 5,061 | 37.31% | 53.60% |

## Honest limits

- Distribution shift: fraud prevalence rises from 0.088568% in training to 0.575582% in validation and 1.285564% in test while legitimate volume collapses, so later precision looks better without the signals improving. Compare strategies within a period, not precision across periods.
- Night is likely a simulator artifact: legitimate traffic collapses overnight while simulated fraud continues, and the clock is artificial. The modifier is kept small and contextual for exactly this reason.
- Amount may proxy simulator behavior: amount equals the origin balance before the transaction in 97.8205% of fraud rows. Excluding balance columns does not remove that pattern, and it is not universal fraud behavior.
- First-seen destination is unusually strong in PaySim, especially for TRANSFER, because fraud destinations rarely repeat. Real mule accounts do repeat, so expect less lift outside this simulation.
- Budgets of 100 and 500 alerts per day are experimental capacity assumptions, not measured investigation capacity at any payments company.
- No production claim: hourly batch monitoring on simulated data, no real-time prevention, no analyst dispositions.

Runtime: 317.2 seconds for the final session script run on the reused step 3 database, plus 248.3 seconds measured for the feature build in the same session. Bronze and Silver were not rebuilt.
