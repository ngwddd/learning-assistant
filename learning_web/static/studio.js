"use strict";

async function examDesk(sid, code, initial) {
  const data = initial?.paper && ["prepared", "active"].includes(initial.paper.status) ? initial :
    {...await api("exam/state", {session_id: sid, node_code: code}), ...(initial ? {paper: initial.paper} : {})};
  const p = data.paper;
  show("独立专项测评");
  const change = async (action, args) => examDesk(sid, code, await api("exam/" + action, args));
  if (!p || ["aborted", "scored"].includes(p.status)) {
    if (p?.status === "scored") {
      result.append(node("h3", p.score.correct + " / " + p.score.possible),
        node("p", p.independent ? "自报独立完成" : "已使用外部帮助"));
      for (const item of p.score.items) {
        const box = section(item.prompt);
        box.append(node("p", "你的答案：" + (item.answer || "未答") + " · 参考：" + item.reference),
          node("p", item.mark + " · " + item.rubric));
        const reason = node("input");
        reason.placeholder = "题目或评分争议的具体原因";
        box.append(reason);
        actions(box, button("提交复核申请", () => change("appeal", {paper_id: p.id, item_id: item.id, reason: reason.value})));
        result.append(box);
      }
      for (const r of p.reviews) result.append(node("p", r.action + " · " + r.reason));
    }
    const size = node("select");
    size.add(new Option("三题专项", "3"));
    size.add(new Option("六题模拟", "6"));
    const clock = node("select");
    for (const [label, value] of [["不限时", "0"], ["10 分钟", "10"], ["20 分钟", "20"]]) {
      clock.add(new Option(label, value));
    }
    const paperOptions = () => ({size: Number(size.value), duration_minutes: Number(clock.value)});
    const sizeLabel = node("label", "专项题量");
    sizeLabel.append(size);
    const clockLabel = node("label", "作答时限");
    clockLabel.append(clock);
    result.append(sizeLabel, clockLabel);
    for (const track of data.node_tracks) {
      actions(result, button("测评当前知识点 · " + data.tracks[track],
        () => change("prepare", {session_id: sid, node_code: code, track, purpose: "node", duration_minutes: Number(clock.value)}), true));
    }
    result.append(node("p", "额外专项独立记录成绩。"));
    for (const [track, label] of Object.entries(data.tracks)) {
      actions(result, button(label, () => change("prepare", {session_id: sid, node_code: code, track, ...paperOptions()})));
    }
    actions(result, button("返回课程与讲解", () => openCourse(sid)));
    return;
  }
  result.append(node("p", (p.purpose === "node" ? "当前知识点" : "额外专项") + " · " + data.tracks[p.track] + " · " + p.objectives.join("、")));
  if (p.status === "prepared") {
    result.append(node("p", "开始后暂停工作区辅导。请保存进度。限时卷到期后只核对已保存答案。"));
    actions(result, button("开始作答", () => change("start", {paper_id: p.id}), true));
  } else {
    result.append(node("p", "开始时间 " + new Date(p.started_at).toLocaleString()));
    if (p.deadline) result.append(node("p", "截止时间 " + new Date(p.deadline).toLocaleString()));
    const inputs = p.items.map(item => {
      const label = node("label", item.prompt);
      const input = node("input");
      input.value = item.answer;
      input.maxLength = 500;
      label.append(input);
      result.append(label);
      return [item.id, input];
    });
    const attempt = () => ({paper_id: p.id, revision: p.revision,
      answers: inputs.map(([id, input]) => ({id, answer: input.value}))});
    const independent = node("input");
    independent.type = "checkbox";
    const statement = node("label", "我独立完成了本卷（自报）");
    statement.prepend(independent);
    result.append(statement);
    actions(result, button("保存草稿", () => change("save", attempt())),
      button("交卷并查看复盘", () => change("submit", {...attempt(), independent: independent.checked}), true));
  }
  actions(result, button("中止此卷并返回课程", async () => {
    if (!window.confirm("中止后这份试卷将关闭。继续吗？")) return;
    await api("exam/abort", {paper_id: p.id, revision: p.revision});
    await openCourse(p.session_id);
  }));
}

async function mediaDesk(sid, code, loaded, activityRevision) {
  const target = {session_id: sid, node_code: code};
  const data = loaded || await api("media/list", target);
  show("视频与主动回忆");
  result.append(node("p", "当前学习目标：" + data.objective),
    node("p", "可跳过视频直接看讲解。打开外链会连接发布方网站。建议为回忆留出两分钟。"));
  actions(result, button("直接进入文字活动", () => nodeActivity(sid, code)));
  for (const e of data.resources.sort((a, b) => Number(b.matches) - Number(a.matches))) {
    const box = section(e.title);
    box.append(node("p", [e.publisher, e.language, e.objective, e.matches ? "匹配本节点" : "资源目录"].join(" · ")));
    const record = async (action, answer) => {
      const linked = activityRevision && e.matches && action === "recall";
      const saved = await api("media/record", {...target, path_id: data.path_id, resource_id: e.id, action,
        ...(answer ? {answer} : {}), ...(linked ? {activity_revision: activityRevision} : {})});
      return linked ? nodeActivity(sid, code) : mediaDesk(sid, code, saved, activityRevision);
    };
    if (e.url) {
      const link = node("a", "在发布方网站观看");
      link.href = e.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      box.append(link);
      actions(box, button("记录我已观看", () => record("watched")));
    } else {
      actions(box, button("重新核验链接", async () => mediaDesk(sid, code, await api("media/check", {...target, resource_id: e.id}), activityRevision)));
    }
    const recall = node("textarea");
    const question = node("label", e.recall_prompt);
    question.append(recall);
    box.append(question);
    actions(box, button("保存目标回忆", () => record("recall", recall.value)),
      button("跳过并继续文字活动", async () => {
        await api("media/record", {...target, path_id: data.path_id, resource_id: e.id, action: "skip"});
        await nodeActivity(sid, code);
      }));
    for (const a of data.activities.filter(a => a.resource_id === e.id)) {
      box.append(node("p", a.action === "recall" ? "我的回忆：" + a.answer : a.action === "watched" ? "已自报观看" : "已跳过"));
    }
    result.append(box);
  }
}
