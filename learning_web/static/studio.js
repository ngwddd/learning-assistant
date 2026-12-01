"use strict";

async function examDesk(sid, code, initial) {
  const data = initial || await api("exam/state", {session_id: sid});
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
    result.append(node("p", "选择一个专项。每卷三题，覆盖三个不同题族；专项成绩单独保存。"));
    for (const [track, label] of Object.entries(data.tracks)) {
      actions(result, button(label, () => change("prepare", {session_id: sid, node_code: code, track})));
    }
    actions(result, button("返回课程与讲解", () => openCourse(sid)));
    return;
  }
  result.append(node("p", data.tracks[p.track] + " · " + p.objectives.join("、")));
  if (p.status === "prepared") {
    result.append(node("p", "开始后暂停工作区辅导。可保存进度、离开再继续，无强制交卷时限。"));
    actions(result, button("开始作答", () => change("start", {paper_id: p.id}), true));
  } else {
    result.append(node("p", "开始时间 " + new Date(p.started_at).toLocaleString()));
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

async function mediaDesk(sid, code, loaded) {
  const target = {session_id: sid, node_code: code};
  const data = loaded || await api("media/list", target);
  show("视频与主动回忆");
  result.append(node("p", "当前学习目标：" + data.objective),
    node("p", "可跳过视频直接看讲解。打开外链会连接发布方网站。建议为回忆留出两分钟。"));
  actions(result, button("直接进入文字活动", () => nodeActivity(sid, code)));
  for (const e of data.resources.sort((a, b) => Number(b.matches) - Number(a.matches))) {
    const box = section(e.title);
    box.append(node("p", [e.publisher, e.language, e.objective, e.matches ? "匹配本节点" : "资源目录"].join(" · ")));
    const record = async (action, answer) => mediaDesk(sid, code, await api("media/record",
      {...target, path_id: data.path_id, resource_id: e.id, action, ...(answer ? {answer} : {})}));
    if (e.url) {
      const link = node("a", "在发布方网站观看");
      link.href = e.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      box.append(link);
      actions(box, button("记录我已观看", () => record("watched")));
    } else {
      actions(box, button("重新核验链接", async () => mediaDesk(sid, code, await api("media/check", {...target, resource_id: e.id}))));
    }
    const recall = node("textarea");
    recall.placeholder = "围绕这个目标，你能独立回忆什么？";
    box.append(recall);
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
