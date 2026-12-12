
### E3 deadline spike (SUBMIT response time, ms; mean ┬▒ 95% CI over seeds)

| Config | Seeds | p50 | p95 | p99 | Jain | Failed |
|---|---|---|---|---|---|---|
| nodelay_off_group | 5 | 29.61 ┬▒ 3.37 | 74.31 ┬▒ 44.39 | 125.85 ┬▒ 65.02 | 0.75 ┬▒ 0.15 | 0 |
| nodelay_off_per_save | 5 | 4565.58 ┬▒ 1419.52 | 10181.30 ┬▒ 14991.06 | 10245.87 ┬▒ 15029.62 | 0.87 ┬▒ 0.23 | 0 |
| nodelay_on_group | 5 | 29.51 ┬▒ 4.67 | 108.68 ┬▒ 87.73 | 144.19 ┬▒ 99.49 | 0.69 ┬▒ 0.23 | 0 |
| nodelay_on_per_save | 5 | 3994.50 ┬▒ 1544.38 | 9043.17 ┬▒ 8529.79 | 9299.59 ┬▒ 8887.92 | 0.87 ┬▒ 0.21 | 160 |

### E5 failures and recovery

| Label | Seed | Clients | Dropped | Lost | Duplicated | Rec p50 s | Rec p95 s | Pass |
|---|---|---|---|---|---|---|---|---|
| v1_threaded | 1 | 200 | 10 | 0 | 0 | 4.17 | 4.46 | True |
| v1_threaded | 2 | 200 | 10 | 0 | 0 | 3.89 | 4.17 | True |
| v1_threaded | 3 | 200 | 10 | 0 | 0 | 3.83 | 4.12 | True |
| v1_threaded | 4 | 200 | 10 | 0 | 0 | 3.98 | 4.31 | True |
| v1_threaded | 5 | 200 | 10 | 0 | 0 | 4.20 | 4.45 | True |
