# STAB-01 · 候选预审

| 候选 | 裁决与核对方法 |
|---|---|
| server.t_*、mcp_tools 内 handler | 动态使用；逐项检查 tool_listing 和 TOOL_MAP 中 callable，不能按直接调用数删除 |
| server._check_measure、server._public_task | 兼容导出；用 rg 搜索测试、演示和历史调用方 |
| Store mixin 方法 | 仍在使用；方法随 Store 组合，由 MCP、HTTP 或本机维护命令调用 |
| Skill references 与 JSON Schema | 运行时资源；使用 Wheel 安装验收确认 |
| 顶层 planner、coach、lessons | 兼容保留；存量直接导入有调用方 |

当前没有批准批量删除的候选。图按 Python 静态导入统计，无法推断外部包使用者。
