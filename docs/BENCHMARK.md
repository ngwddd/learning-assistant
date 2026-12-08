# 性能基准 / Benchmarks

在本机 Windows 使用 4 个隔离工作区，每个工作区含 5,000 张合成卡片及 5,000 条合成回忆事件。每档运行 20 次 HTTP 日程读取及 20 次 HTTP 创建目标。

| 并发工作线程 / Workers | 日程 P95 / Agenda | 目标写入 P95 / Goal writes | HTTP 失败 / Failures |
| ---: | ---: | ---: | ---: |
| 1 | 79.4 ms | 29.6 ms | 0/40 |
| 5 | 231.2 ms | 238.3 ms | 0/40 |
| 10 | 706.5 ms | 696.0 ms | 0/40 |
| 20 | 1,121.6 ms | 1,136.9 ms | 0/40 |

Windows loopback HTTP measurements report synthetic request concurrency. Actual Railway performance and model latency require separate measurements.

```sh
python -X utf8 scripts/verify_memory_scale.py --events 5000 --repetitions 20 --mixed --workers 1 5 10 20 --workspaces 4
```
