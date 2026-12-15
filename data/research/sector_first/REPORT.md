# Sector-first test, data to 2026-12-15

Frozen file fingerprint: `5fa2734999a11ec0`. Backtest from 2008-01-01; 499 stocks in the price file; sector labels are today's NSE industries applied to all years (no point-in-time labels or membership).

Six variants were tried, so any win has to be judged against that many tries.

## Results (after costs and tax)

|                                             |   CAGR % |   Vol % |   Sharpe |   Max DD % |   Longest under water (yrs) |   CAGR 1st half % |   CAGR 2nd half % |   Last 2 yrs % |   Turnover x/yr |   In stocks % |   Rs 1 became |
|:--------------------------------------------|---------:|--------:|---------:|-----------:|----------------------------:|------------------:|------------------:|---------------:|----------------:|--------------:|--------------:|
| A Frozen plan (3 per industry)              |    18.55 |   16.1  |     0.76 |     -21.78 |                        2.67 |             17.02 |             20.03 |          -4.86 |            3.32 |         63.31 |         25.14 |
| B Frozen, 2 per industry (control)          |    16.85 |   15.93 |     0.67 |     -24.54 |                        2.88 |             14.87 |             18.81 |          -5.53 |            3.45 |         63.47 |         19.12 |
| C Sector-first: top 5 sectors, 2 each       |    16.33 |   15.71 |     0.65 |     -24.59 |                        2.94 |             15.07 |             17.58 |          -6.06 |            3.83 |         63.89 |         17.6  |
| D Sector-first: top 4 sectors, 3 each       |    17.17 |   15.83 |     0.7  |     -22.48 |                        2.75 |             16.39 |             17.85 |          -0.3  |            3.64 |         64.25 |         20.14 |
| E Sector-first: top 6 sectors, 2 each       |    16.62 |   15.73 |     0.67 |     -22.25 |                        2.92 |             14.92 |             18.33 |          -6.3  |            3.62 |         63.85 |         18.42 |
| F Sector-first: top 5, 2 each, median score |    13.2  |   15.55 |     0.48 |     -22.03 |                        2.83 |             12.21 |             14.18 |          -1.09 |            4.6  |         64.14 |         10.48 |
| Nifty 500 (price index)                     |     8.25 |   19.74 |     0.18 |     -64.26 |                        6.35 |              4.65 |             12    |           3.6  |          nan    |        nan    |          4.49 |

## Calendar years, %

|   Date |   A Frozen plan (3 per industry) |   B Frozen, 2 per industry (control) |   C Sector-first: top 5 sectors, 2 each |   D Sector-first: top 4 sectors, 3 each |   E Sector-first: top 6 sectors, 2 each |   F Sector-first: top 5, 2 each, median score |   Nifty 500 (price index) |
|-------:|---------------------------------:|-------------------------------------:|----------------------------------------:|----------------------------------------:|----------------------------------------:|----------------------------------------------:|--------------------------:|
|   2008 |                            nan   |                                nan   |                                   nan   |                                   nan   |                                   nan   |                                         nan   |                     nan   |
|   2009 |                             59.6 |                                 47.6 |                                    49.5 |                                    59.3 |                                    49.7 |                                          46.2 |                      88.6 |
|   2010 |                             14.3 |                                 16.8 |                                    21.7 |                                    25.4 |                                    16.6 |                                          17.3 |                      14.1 |
|   2011 |                             -8.2 |                                 -7.5 |                                    -6.9 |                                   -11.4 |                                    -7.1 |                                          -8.4 |                     -27.2 |
|   2012 |                             30.2 |                                 34.3 |                                    32   |                                    26   |                                    33   |                                          30.9 |                      31.8 |
|   2013 |                              0.9 |                                 -2.5 |                                    -8.3 |                                    -7.1 |                                    -8.1 |                                          -6.8 |                       3.6 |
|   2014 |                             96.2 |                                 86.1 |                                    71.2 |                                    99.2 |                                    77.1 |                                          62.2 |                      37.8 |
|   2015 |                              0.6 |                                 -0.5 |                                    10.7 |                                     0.7 |                                     6.7 |                                           6.3 |                      -0.7 |
|   2016 |                              2.6 |                                  2.6 |                                     5.3 |                                     3.6 |                                     3.2 |                                          -1.2 |                       3.8 |
|   2017 |                             45.9 |                                 40.4 |                                    34.7 |                                    43   |                                    42.6 |                                          28.6 |                      35.9 |
|   2018 |                             -8.3 |                                 -9.9 |                                   -13.9 |                                   -13.7 |                                   -13.6 |                                         -11.9 |                      -3.4 |
|   2019 |                              0.6 |                                 -2.2 |                                    -2.8 |                                    -3.6 |                                    -1.7 |                                          -3.6 |                       7.7 |
|   2020 |                             38.9 |                                 37.9 |                                    26.6 |                                    37.5 |                                    30.2 |                                          41   |                      16.7 |
|   2021 |                             93.8 |                                 82.4 |                                    87.6 |                                    85.6 |                                    85.4 |                                          53.2 |                      30.2 |
|   2022 |                             -1.6 |                                 -2.9 |                                    -4.1 |                                    -5.2 |                                    -8   |                                         -10.3 |                       3   |
|   2023 |                             56.2 |                                 62.5 |                                    59.8 |                                    53.7 |                                    61.1 |                                          42.9 |                      25.8 |
|   2024 |                             26   |                                 25.3 |                                    30.3 |                                    24.2 |                                    37.3 |                                          28.4 |                      15.2 |
|   2025 |                             -7.4 |                                -11.5 |                                   -11.4 |                                    -8   |                                   -10.3 |                                         -11.9 |                       6.7 |
|   2026 |                              0.6 |                                  4.4 |                                     4.8 |                                     6.2 |                                     2.8 |                                          10.3 |                       1.4 |

## How different the picks are from the frozen plan (every 21st day, no holdings carried)

|                                             |   overlap |   picks |   sectors |
|:--------------------------------------------|----------:|--------:|----------:|
| C Sector-first: top 5 sectors, 2 each       |      0.71 |    9.69 |      4.85 |
| D Sector-first: top 4 sectors, 3 each       |      0.76 |    9.74 |      3.91 |
| E Sector-first: top 6 sectors, 2 each       |      0.76 |    9.69 |      5.69 |
| F Sector-first: top 5, 2 each, median score |      0.58 |    9.69 |      4.85 |
