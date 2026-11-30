# STAB-01 · 候选预审

| 候选 | 裁决与核对方法 |
|---|---|
| server.t_*、mcp_tools 内 handler | 动态使用；逐项检查 tool_listing 和 TOOL_MAP 中 callable，不能按直接调用数删除 |
| server._check_measure、server._public_task | 兼容导出；用 rg 搜索测试、演示和历史调用方 |
| Store mixin 方法 | 仍在使用；方法随 Store 组合，由 MCP、HTTP 或本机维护命令调用 |
| Skill references 与 JSON Schema | 运行时资源；使用 Wheel 安装验收确认 |
| 顶层 planner、coach、lessons | 兼容保留；存量直接导入有调用方 |

当前没有批准批量删除的候选。图按 Python 静态导入统计，无法推断外部包使用者。

## 0.1.9 函数级复核

651 个生产函数和方法进入 AST 清单。仓库内引用分析给出 10 个零引用名字：urllib 的 redirect_request，HTMLParser 的 handle_data / handle_starttag / handle_endtag，HTTP Handler 的 do_GET / do_OPTIONS / do_POST / log_error / log_message，以及 server.__getattr__。逐项保留，分别由标准库或模块属性协议调用。确认并移除 4 个无用导入。没有足够证据删除其他函数。

CI 的 maintenance-evidence 制品保留每个函数的位置、出站调用表达式、Ruff 和 Vulture 候选。名字相同、反射、第三方调用及动态注册均需人工判读。安装后的 15 个旧导入分别在干净解释器复核。