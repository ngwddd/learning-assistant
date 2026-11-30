# 性能基线 / Benchmark results

Windows, synthetic local workspace. Mixed calls pair agenda reads with goal writes. Provider network time excluded. Lock timings come from a test-only wrapper. Allocation peak covers Python allocations during the statistics query. First series uses 100 requests of each type. The shorter paired runs use 12 each and can have only 24 outstanding calls. Machine load and queue order vary.

## 0.1.9 / 100

```text
5000 cards; 250000 historical synthetic recall events
due queue: n=100, P50 9.6 ms, P95 10.5 ms, P99 11.3 ms
daily agenda: n=100, P50 99.5 ms, P95 105.7 ms, P99 109.0 ms
recall statistics: n=100, P50 1709.9 ms, P95 1774.3 ms, P99 1799.2 ms
SQLite single-row commit: n=100, P50 2.2 ms, P95 2.6 ms, P99 2.9 ms
statistics Python allocations peak: 2.08 MiB
application workers=2: failures=0/200 {}
application workers=2 workspace lock wait: n=200, P50 56.1 ms, P95 112.2 ms, P99 116.7 ms
application workers=2 agenda read: n=100, P50 115.3 ms, P95 120.5 ms, P99 123.9 ms
application workers=2 goal write: n=100, P50 115.9 ms, P95 120.9 ms, P99 124.3 ms
HTTP workers=2: failures=0/200 {}
HTTP workers=2 workspace lock wait: n=200, P50 40.6 ms, P95 117.2 ms, P99 121.2 ms
HTTP workers=2 agenda read: n=100, P50 133.4 ms, P95 247.1 ms, P99 267.0 ms
HTTP workers=2 goal write: n=100, P50 128.7 ms, P95 139.0 ms, P99 146.5 ms
application workers=10: failures=0/200 {}
application workers=10 workspace lock wait: n=200, P50 492.7 ms, P95 580.9 ms, P99 606.2 ms
application workers=10 agenda read: n=100, P50 570.2 ms, P95 596.1 ms, P99 618.8 ms
application workers=10 goal write: n=100, P50 571.1 ms, P95 596.6 ms, P99 618.6 ms
HTTP workers=10: failures=0/200 {}
HTTP workers=10 workspace lock wait: n=200, P50 521.0 ms, P95 634.5 ms, P99 726.6 ms
HTTP workers=10 agenda read: n=100, P50 644.6 ms, P95 761.6 ms, P99 766.4 ms
HTTP workers=10 goal write: n=100, P50 633.9 ms, P95 655.2 ms, P99 756.5 ms
application workers=50: failures=0/200 {}
application workers=50 workspace lock wait: n=200, P50 2888.6 ms, P95 2998.7 ms, P99 3005.6 ms
application workers=50 agenda read: n=100, P50 2986.0 ms, P95 3006.8 ms, P99 3015.5 ms
application workers=50 goal write: n=100, P50 2988.2 ms, P95 3009.0 ms, P99 3016.1 ms
HTTP workers=50: failures=0/200 {}
HTTP workers=50 workspace lock wait: n=200, P50 3317.5 ms, P95 3438.0 ms, P99 3475.0 ms
HTTP workers=50 agenda read: n=100, P50 3437.9 ms, P95 3521.4 ms, P99 3616.5 ms
HTTP workers=50 goal write: n=100, P50 3391.5 ms, P95 3486.4 ms, P99 3559.9 ms
```

## 0.1.8 / 12

```text
5000 cards; 250000 historical synthetic recall events
due queue: n=12, P50 9.6 ms, P95 11.5 ms, P99 11.5 ms
daily agenda: n=12, P50 107.3 ms, P95 112.1 ms, P99 112.1 ms
recall statistics: n=12, P50 1770.9 ms, P95 1883.7 ms, P99 1883.7 ms
SQLite single-row commit: n=12, P50 2.1 ms, P95 3.8 ms, P99 3.8 ms
application workers=2: failures=0/24 {}
application workers=2 workspace lock wait: n=24, P50 58.1 ms, P95 111.8 ms, P99 115.6 ms
application workers=2 agenda read: n=12, P50 116.9 ms, P95 122.9 ms, P99 122.9 ms
application workers=2 goal write: n=12, P50 117.5 ms, P95 123.8 ms, P99 123.8 ms
HTTP workers=2: failures=0/24 {}
HTTP workers=2 workspace lock wait: n=24, P50 7.3 ms, P95 117.2 ms, P99 123.6 ms
HTTP workers=2 agenda read: n=12, P50 131.6 ms, P95 188.8 ms, P99 188.8 ms
HTTP workers=2 goal write: n=12, P50 129.5 ms, P95 196.7 ms, P99 196.7 ms
application workers=10: failures=0/24 {}
application workers=10 workspace lock wait: n=24, P50 469.3 ms, P95 571.5 ms, P99 572.4 ms
application workers=10 agenda read: n=12, P50 573.4 ms, P95 579.0 ms, P99 579.0 ms
application workers=10 goal write: n=12, P50 574.0 ms, P95 580.7 ms, P99 580.7 ms
HTTP workers=10: failures=0/24 {}
HTTP workers=10 workspace lock wait: n=24, P50 539.2 ms, P95 659.2 ms, P99 660.7 ms
HTTP workers=10 agenda read: n=12, P50 658.4 ms, P95 792.1 ms, P99 792.1 ms
HTTP workers=10 goal write: n=12, P50 656.0 ms, P95 675.7 ms, P99 675.7 ms
application workers=50: failures=0/24 {}
application workers=50 workspace lock wait: n=24, P50 696.7 ms, P95 1288.6 ms, P99 1396.1 ms
application workers=50 agenda read: n=12, P50 752.3 ms, P95 1395.7 ms, P99 1395.7 ms
application workers=50 goal write: n=12, P50 760.1 ms, P95 1402.6 ms, P99 1402.6 ms
HTTP workers=50: failures=0/24 {}
HTTP workers=50 workspace lock wait: n=24, P50 772.2 ms, P95 1277.5 ms, P99 1283.3 ms
HTTP workers=50 agenda read: n=12, P50 836.1 ms, P95 1538.1 ms, P99 1538.1 ms
HTTP workers=50 goal write: n=12, P50 906.1 ms, P95 1299.8 ms, P99 1299.8 ms
```

## 0.1.9 / 12

```text
5000 cards; 250000 historical synthetic recall events
due queue: n=12, P50 9.2 ms, P95 11.2 ms, P99 11.2 ms
daily agenda: n=12, P50 99.3 ms, P95 102.5 ms, P99 102.5 ms
recall statistics: n=12, P50 1747.6 ms, P95 1826.3 ms, P99 1826.3 ms
SQLite single-row commit: n=12, P50 1.8 ms, P95 3.7 ms, P99 3.7 ms
application workers=2: failures=0/24 {}
application workers=2 workspace lock wait: n=24, P50 57.6 ms, P95 111.8 ms, P99 113.7 ms
application workers=2 agenda read: n=12, P50 118.0 ms, P95 120.7 ms, P99 120.7 ms
application workers=2 goal write: n=12, P50 118.6 ms, P95 122.1 ms, P99 122.1 ms
HTTP workers=2: failures=0/24 {}
HTTP workers=2 workspace lock wait: n=24, P50 50.0 ms, P95 120.6 ms, P99 124.7 ms
HTTP workers=2 agenda read: n=12, P50 140.3 ms, P95 273.4 ms, P99 273.4 ms
HTTP workers=2 goal write: n=12, P50 132.4 ms, P95 199.3 ms, P99 199.3 ms
application workers=10: failures=0/24 {}
application workers=10 workspace lock wait: n=24, P50 473.6 ms, P95 577.4 ms, P99 578.5 ms
application workers=10 agenda read: n=12, P50 578.3 ms, P95 585.7 ms, P99 585.7 ms
application workers=10 goal write: n=12, P50 580.8 ms, P95 586.2 ms, P99 586.2 ms
HTTP workers=10: failures=0/24 {}
HTTP workers=10 workspace lock wait: n=24, P50 521.9 ms, P95 634.8 ms, P99 637.5 ms
HTTP workers=10 agenda read: n=12, P50 645.7 ms, P95 758.4 ms, P99 758.4 ms
HTTP workers=10 goal write: n=12, P50 636.2 ms, P95 660.6 ms, P99 660.6 ms
application workers=50: failures=0/24 {}
application workers=50 workspace lock wait: n=24, P50 692.5 ms, P95 1292.6 ms, P99 1398.5 ms
application workers=50 agenda read: n=12, P50 747.5 ms, P95 1398.2 ms, P99 1398.2 ms
application workers=50 goal write: n=12, P50 756.1 ms, P95 1408.0 ms, P99 1408.0 ms
HTTP workers=50: failures=0/24 {}
HTTP workers=50 workspace lock wait: n=24, P50 819.2 ms, P95 1447.1 ms, P99 1461.7 ms
HTTP workers=50 agenda read: n=12, P50 887.5 ms, P95 1591.2 ms, P99 1591.2 ms
HTTP workers=50 goal write: n=12, P50 894.2 ms, P95 1598.2 ms, P99 1598.2 ms
```
