# 学习助手 Alpha 0.0.2

本版以 Alpha 0.0.1 审计为依据，重点是区分练习结果与学习成果。

## 判分与掌握度

- 短答案题新增预设答案键。verification.type 可用 numeric 或 exact，数字可设绝对容差。提交 finish 的原答案后由程序核对，题目列表只显示核对方式。预设答案键由课程作者提供，仍需核对题目与答案键本身。
- assurance 标记 deterministic、human_review、model_review、pending 或 self_report。人工审核从本机的 `--human-judge TASK_ID VERDICT REASON` 入口确认。开放题保留模型复核。
- mastery 单独报告 unassessed、initial、independent、delayed 和 transfer。获得独立状态需要两道不同题无提示答对。延迟状态要有相隔至少 24 小时的无提示正确作答，迁移状态要再通过一道标记为迁移的不同题。node_passed 继续表示阶段练习就绪。

## 资料与数据

- `data/evidence.json` 的手动记录须包含 session_id、node_code、observed_at、origin、kind 和 payload。整课证据可用 node_code: "course"，时间使用带时区的 ISO 8601。没有归属的旧记录需补录归属。
- 调研记录支持定位和引文。本地已扫描文本可核对引文是否出现。在线引文标为已提供但未核对，仍需由模型或人工查原址。
- 备份恢复在临时 SQLite 库做迁移、完整性和表结构检查，然后另存当前库，再由 SQLite 事务覆盖。恢复由用户执行 `python server.py --root <数据目录> --restore <快照名>`，输入 YES。MCP 仍可列出和创建快照。
- MCP 连接需要完成初始化通知才运行工具。单个消息上限为 1 MiB。资料在读取前检查实际打开的文件句柄。

## 安装与验收

本版添加 MIT 许可证、Windows/Linux CI 和 Python 安装配置。`python -m pip install .` 后可以运行 `study-path --version`，也可从源目录运行 `python server.py --version`。

软件验收使用 `python -X utf8 verify_mvp.py`。模拟学习者验证了判分与跨日状态，AUSMAT 真实学习者和不同模型的判分一致性需要单独实测。
