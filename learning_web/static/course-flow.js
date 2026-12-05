"use strict";

function courseFrame(course, title, step) {
  show(title);
  result.dataset.flow = "course";
  const trail = node("div", "", "course-trail");
  trail.append(button(course.title, () => {
    const body = [...result.childNodes], points = [...$("#learning-points").childNodes], scroll = window.scrollY;
    courseOutline(course, () => {
      resetView();
      result.replaceChildren(...body);
      $("#learning-points").replaceChildren(...points);
      result.focus({preventScroll:true});
      window.scrollTo({top:scroll, behavior:"instant"});
    });
  }));
  if (step) trail.append(node("span", step));
  result.prepend(trail);
  if (course.data.latest_stage_feedback && title !== "阶段检查") {
    const viewFeedback = button("查看上次阶段检查", () => {
      const latest = course.data.latest_stage_feedback;
      const previous = result.querySelector("[data-checkpoint-feedback]");
      const feedback = stageFeedback(latest, latest.criteria);
      if (previous) previous.replaceWith(feedback);
      else viewFeedback.after(feedback);
      feedback.focus();
    });
    trail.after(viewFeedback);
  }
  if (course.unit) learningPoints(course.unit.name, course.lesson?.terms || [], course.unit.practice);
  focusLearningResult();
}

function courseOutline(course, back) {
  show("课程目录");
  const {sid, data, code, title} = course;
  const list = node("ol", "", "path-bands");
  for (const band of data.path.spec.bands) {
    const item = node("li", band.name);
    const outline = node("ul");
    for (const id of band.nodes) {
      const unit = data.path.spec.nodes.find(entry => entry.code === id);
      if (!unit) continue;
      const point = node("li", unit.name);
      if (id === code) point.append(node("span", "当前学习", "current-unit"));
      outline.append(point);
    }
    item.append(outline);
    list.append(item);
  }
  result.append(node("p", title, "line-note"), list);
  actions(result, button("返回学习", back || (() => openCourse(sid, undefined, {code})), true),
    button("课程设置", () => courseSettings(course)));
  focusLearningResult();
}

async function courseSettings(course) {
  const {sid, data, code} = course;
  courseFrame(course, "课程设置");
  if (code) {
    actions(result, button("复习选择题", () => openLessonQuiz(sid, code, course.unit.name)),
      button("相关视频", () => mediaDesk(sid, code)),
      button("独立专项测评", () => examDesk(sid, code)));
  }
  const storage = await workspaceKey("replan:" + sid);
  const replan = node("details");
  replan.append(node("summary", "调整后续路径"),
    adjustment(data.path.spec.bands, sid, tabStorage.json(storage), storage));
  result.append(replan);
  const methods = node("details");
  methods.append(node("summary", "学习方法与资料"));
  methods.addEventListener("toggle", () => {
    if (!methods.open || methods.childElementCount > 1) return;
    perform(async () => {
      const domain = await api("domain/strategy", {session_id: sid});
      if (methods.childElementCount === 1) methods.append(domainWorkbench(domain, code, sid));
    });
  });
  result.append(methods);
}

async function openCourse(sid, focusReview, stage) {
  state.session = sid;
  if (state.sessionKey) {
    tabStorage.setItem(state.sessionKey, sid);
    tabStorage.removeItem(state.sessionKey + ":quiz");
  }
  const data = await api("learning/state", {session_id: sid});
  rememberActivity({type: "course", id: sid});
  const title = data.session?.title || "学习路径";
  const {view} = state;
  const storage = stage?.workflow?.storage || await workspaceKey("course");
  view.signal.throwIfAborted();
  const savedJob = stage?.workflow?.job || readCourseJob(storage);
  const job = savedJob?.sessionId === sid ? savedJob : !data.path && data.draft ? {
    id: crypto.randomUUID(), sessionId: sid, goal: data.session.raw_goal,
    revision: 0, materialRefs: data.draft.material_refs || []
  } : null;
  if (job && !job.goal) job.goal = data.session.raw_goal;
  const workflow = {job, storage};
  if (!data.path) {
    if (data.draft) return showCourseDraft(sid, data.draft, workflow);
    show("课程草案");
    result.append(node("p", title));
    courseMaterialNote(job);
    const generate = async () => {
      if (data.session.stage === "A") {
        await api("goals/confirm", {session_id: sid, terminal: data.session.raw_goal});
      }
      if (job?.configure) return prepareCourse(sid, job, storage);
      await draftCourse(sid, workflow);
    };
    actions(result, button("生成学习路径", generate, true),
      button("放弃草案", () => discardCourse({sessionId: sid}, storage)));
    focusLearningResult();
    if (stage?.generate) await generate();
    return;
  }
  if (job) clearCourseJob(storage, sid);
  const exam = await api("exam/state", {session_id: sid});
  if (exam.paper?.status === "active") return examDesk(exam.paper.session_id, exam.paper.node_code, exam);
  const practice = data.practice || {};
  if (stage?.retest && !practice.review_nodes?.includes(focusReview)) {
    const due = practice.mastery_practice?.[focusReview]?.available_at;
    show("课程复测");
    result.append(node("p", due ? translate("下次复测") + " · " + formatAccountTime(due)
      : "该知识点当前没有已开放的复测。可查看讲解或返回能力档案。"));
    actions(result, button("打开节点讲解", () => nodeActivity(sid, focusReview)),
      button("返回能力档案", () => abilityProfile()));
    return;
  }
  const review = stage?.optionalTransfer || practice.review_nodes?.includes(focusReview) ? focusReview : practice.review_nodes?.[0];
  const code = stage?.code || review || practice.ready_nodes?.[0] ||
    (data.pending_judgments || [])[0]?.node_code;
  const unit = data.path.spec.nodes.find(item => item.code === code);
  const course = {sid, data, title, code, unit, review: code != null && code === review,
    optionalTransfer: !!stage?.optionalTransfer};
  if (stage?.expectedPath && data.path.path_id !== stage.expectedPath) {
    show("来源路径已变更");
    result.append(node("p", "这个来源属于旧路径。可以从课程目录查看历史版本。"));
    actions(result, button("打开课程目录", () => openCourse(sid)));
    return;
  }
  if (stage?.goPractice && (!unit || !practice.ready_nodes?.includes(code) && !practice.review_nodes?.includes(code))) {
    show("此节点暂不可练习");
    if (unit) actions(result, button("打开节点讲解", () => nodeActivity(sid, code)));
    actions(result, button("返回能力档案", abilityProfile));
    return;
  }
  if (stage?.readOnly && unit) {
    course.lesson = (await api("learning/lesson", courseScope(course))).lesson;
    return courseBasics(course);
  }
  if (!unit && practice.checkpoint_ready) {
    const gate = await api("learning/gate", {session_id: sid});
    courseFrame(course, "阶段检查");
    if (gate.band && gate.checkpoint) result.append(checkpointBlock(gate, sid));
    return;
  }
  if (!unit) {
    courseFrame(course, title);
    if ((practice.complete || data.stage === "G") && !Object.keys(data.mastery_gaps || {}).length) {
      actions(result, button("查看结课", () => graduationSummary(course), true));
    } else {
      const dates = Object.values(practice.mastery_practice || {}).map(item => item.available_at).filter(Boolean).sort();
      result.append(node("p", dates[0] ? translate("下次复测") + " · " + formatAccountTime(dates[0])
        : "当前没有待做内容，可以查看课程目录。", "lesson-copy"));
    }
    return;
  }
  const pending = (data.pending_judgments || []).find(item => item.node_code === code);
  if (pending && !stage?.basics) return coursePending(course, pending);
  if (stage?.basics || !course.review && !data.completed_lessons?.includes(code)) {
    course.lesson = (await api("learning/lesson", courseScope(course))).lesson;
    return courseBasics(course);
  }
  return coursePractice(course);
}

function courseScope(course) {
  return {session_id: course.sid, node_code: course.code};
}

function nodeActivity(sid, code, expectedPath) {
  return openCourse(sid, undefined, {code, basics: true, readOnly: true, expectedPath});
}

function courseBasics(course) {
  courseFrame(course, course.unit.name, "基础概念");
  const {lesson} = course;
  if (!lesson) {
    result.append(node("p", "本节还没有讲解。先补上基础和完整例子，再开始练习。", "lesson-copy"));
    actions(result, button("准备本节讲解", async () => {
      await api("domain/lesson", courseScope(course));
      await openCourse(course.sid, undefined, {code: course.code, basics: true});
    }, true));
    return;
  }
  result.append(inquiryText(lesson.explanation, "lesson-copy"));
  if (lesson.terms?.length) {
    const terms = node("ul", "", "lesson-terms");
    for (const term of lesson.terms) terms.append(node("li", term));
    result.append(terms);
  }
  const extra = node("div", "", "lesson-help");
  const explain = button("换个例子讲", async () => {
    const reply = await api("learning/lesson_help", courseScope(course), undefined, "lesson-help:" + await requestHash({...courseScope(course), digest: lesson.content_digest}));
    extra.replaceChildren(node("h3", "另一种解释"), inquiryText(reply.answer, "lesson-copy"));
    explain.hidden = true;
  });
  actions(result, ...(lesson.example ? [button("看完整例子", () => readCourseExample(course, null, true), true)] : []), explain);
  result.append(extra);
}

async function readCourseExample(course, after, allowPractice = false) {
  course.lesson = (await api("learning/lesson", courseScope(course))).lesson;
  if (!course.lesson?.example) return courseBasics(course);
  // Preserve the actual controls, including draft answers and their event handlers.
  const rail = $("#learning-points");
  function snapshot() {
    return {body: [...result.childNodes], points: [...rail.childNodes], scroll: window.scrollY};
  }
  function restore(page) {
    resetView();
    result.replaceChildren(...page.body);
    rail.replaceChildren(...page.points);
    result.focus({preventScroll: true});
    window.scrollTo({top: page.scroll, behavior: "instant"});
  }
  const previous = snapshot();
  courseExample(course, allowPractice);
  const next = snapshot();
  const back = button("上一步", () => {
    next.scroll = window.scrollY;
    restore(previous);
    const forward = button("下一步", () => {
      previous.scroll = window.scrollY;
      forward.remove();
      restore(next);
    });
    result.querySelector(".course-trail")?.append(forward);
  });
  result.querySelector(".course-trail")?.prepend(back);
  if (after) actions(result, after);
  next.body = [...result.childNodes];
}

function courseExample(course, allowPractice = true) {
  courseFrame(course, course.unit.name, "完整示范");
  const {lesson} = course;
  result.append(inquiryText(lesson.example.prompt, "exercise-prompt"),
    inquiryText(lesson.example.walkthrough, "lesson-copy"));
  const practice = course.data.practice;
  const canPractise = allowPractice &&
    (practice?.ready_nodes?.includes(course.code) || practice?.review_nodes?.includes(course.code));
  actions(result, ...(canPractise ? [button("做一道练习", async () => {
    await api("learning/lesson", {...courseScope(course), completed: true, content_digest: lesson.content_digest});
    await coursePractice(course);
  }, true)] : []), button("回看基础", () => courseBasics(course)));
}

async function coursePractice(course, retry, {retryPaused = false, selectedTaskId} = {}) {
  const {sid, data, code, review, optionalTransfer} = course;
  const variant = optionalTransfer ? {optional_transfer: true} : {};
  const day = await api("learning/day", {session_id: sid});
  if (day.paused_until || (day.remaining_daily_minutes ?? day.remaining_weekly_minutes) === 0) {
    courseFrame(course, course.unit.name, review ? "复测" : "练习");
    result.append(node("p", day.paused_until ? day.message
      : day.warnings?.[0] || "今天的学习时间已用完。下次可以从这里继续。", "lesson-copy"));
    actions(result, button("回看例子", () => readCourseExample(course)));
    return;
  }
  if (!review && data.practice?.method_nodes?.[code]) {
    const chain = await api("domain/execution", courseScope(course));
    if (!chain.execution_passed) {
      courseFrame(course, course.unit.name, "练习");
      result.append(methodSteps(chain, sid));
      actions(result, button("回看例子", () => readCourseExample(course)));
      return;
    }
  }
  let task;
  if (review) {
    const current = await api("learning/review_tasks", {...courseScope(course), ...variant});
    task = selectedTaskId ? current.tasks.find(item => item.id === selectedTaskId) : current.tasks[0];
  } else {
    task = day.tasks.find(item => item.node_code === code && (!selectedTaskId || item.id === selectedTaskId));
  }
  if (task && !retry) return courseExercise(course, task);
  courseFrame(course, course.unit.name, review ? "复测" : "练习");
  if (selectedTaskId) {
    result.append(node("p", "已生成新的补练题，但暂不在当前学习安排中。请从今日学习继续。", "lesson-copy"));
    actions(result, button("今日学习", () => todayDesk()), button("返回课程与讲解", () => openCourse(sid)));
    return;
  }
  const waiting = day && (day.remaining_daily_minutes === 0 || day.warnings?.length && !day.next_task);
  if (waiting) {
    result.append(node("p", day.warnings?.[0] || "今天的学习时间已用完。下次可以从这里继续。", "lesson-copy"));
    actions(result, button("回看例子", () => readCourseExample(course)));
    return;
  }
  const failure = node("p", "", "practice-hint");
  failure.hidden = !retryPaused;
  if (retryPaused) labelText(failure, "这道练习没能生成。可以重试，或回看例子。");
  failure.setAttribute("role", "status");
  result.append(failure);
  const generate = async () => {
    failure.hidden = true;
    let response;
    try {
      response = await api("learning/next_exercise", {...courseScope(course), ...variant, review, ...(retry && {retry_task_id: retry})});
    } catch (error) {
      if (!["E_MODEL_OUTPUT", "E_SCHEMA", "E_EXERCISE_ALIGNMENT", "E_EXERCISE_DURATION"].includes(error.code)) throw error;
      failure.hidden = false;
      labelText(failure, error.code === "E_EXERCISE_DURATION" ? error.message
        : "这道练习没能生成。可以重试，或回看例子。");
      labelText(control, "重试生成");
      return;
    }
    await coursePractice(course, undefined, retry ? {selectedTaskId: response.task_id} : {});
  };
  const control = button(retry ? "重试生成" : optionalTransfer ? "生成迁移题" : "开始练习", generate, true);
  control.hidden = !!retry && !retryPaused;
  if (optionalTransfer) actions(result, control, button("返回能力档案", () => abilityProfile()));
  else actions(result, control, button("回看例子", () => readCourseExample(course,
    button("返回练习", () => coursePractice(course, retry, {retryPaused: !!retry})))));
  if (retry && !retryPaused) {
    try { await generate(); } finally { control.hidden = false; }
  }
}

async function savedFeedback(sid, attemptId, back) {
  const {feedback} = await api("learning/feedback", {session_id: sid, ...(attemptId && {attempt_id: attemptId})});
  show("上次作答反馈");
  if (feedback) {
    result.append(node("p", {ok: "这题答对了", partial: "核心思路有了，再补充一下", fail: "这一点可以再试试",
      undecidable: "现有证据不足"}[feedback.judge], "line-note"),
      inquiryText(feedback.prompt || ""), inquiryText(feedback.answer || "", "learner-answer"));
    if (feedback.reason) result.append(gradingFeedback(feedback));
    if (feedback.task_id && feedback.judge !== "undecidable") {
      const explanation = node("div");
      const showSolution = button("查看本题解析", async () => {
        const solved = await api("learning/explain", {session_id: sid, task_id: feedback.task_id});
        const solution = inquiryText(solved.answer, "lesson-copy");
        explanation.replaceChildren(solution);
        solution.tabIndex = -1;
        solution.focus();
        showSolution.hidden = true;
      });
      actions(result, showSolution);
      result.append(explanation);
    }
  } else result.append(node("p", "还没有可查看的批改记录。"));
  actions(result, button("返回记录", back));
  focusLearningResult();
}

function courseExercise(course, task, saved = "", assist = "") {
  courseFrame(course, course.unit.name, course.review ? "复测" : "练习");
  result.append(inquiryText(task.prompt, "exercise-prompt"));
  const draftKey = state.sessionKey ? state.sessionKey + ":answer:" + course.sid + ":" + task.id : "";
  const field = input("你的答案", result, input => {
    input.rows = 3;
    input.maxLength = 8000;
    input.value = draftCache.read(draftKey) ?? saved;
  }, "textarea");
  const draftStatus = node("p", "", "line-note");
  draftStatus.setAttribute("role", "status");
  const memoryOnly = "作答暂存在此页面，刷新可能丢失。";
  labelText(draftStatus, sensitiveDraftAllowed() && draftCache.read(draftKey) !== null
    ? "已载入未提交草稿。刷新前请确认保存状态。" : memoryOnly);
  result.append(draftStatus);
  let draftRevision = 0;
  let confirmed = field.value;
  if (draftKey) field.addEventListener("input", async () => {
    const revision = ++draftRevision;
    const value = field.value;
    labelText(draftStatus, sensitiveDraftAllowed() ? "正在保存本标签页的草稿…" : memoryOnly);
    if (await draftCache.write(draftKey, value, {urgent: true}) && revision === draftRevision) {
      confirmed = value;
      labelText(draftStatus, "草稿已保存在本标签页，尚未提交。");
    } else if (revision === draftRevision) labelText(draftStatus, memoryOnly);
  });
  window.addEventListener("beforeunload", event => {
    if (field.value === confirmed || !field.value && !draftRevision) return;
    event.preventDefault();
    event.returnValue = "";
  }, {signal: state.view.signal});
  if (task.answer_unit) result.append(node("p", translate("答案单位") + " · " + task.answer_unit, "line-note"));
  else if (task.verification_type === "numeric") result.append(node("p", "填写最终数值", "line-note"));
  const feedback = node("p", assist, "practice-hint");
  feedback.setAttribute("role", "status");
  feedback.hidden = !assist;
  result.append(feedback);
  const scope = {session_id: course.sid, task_id: task.id};
  const submit = async () => {
    const answer = field.value.trim();
    if (!answer) throw new Error("请先填写答案");
    stopVoiceSession();
    const controls = [...result.querySelectorAll("button, input, textarea")].filter(control => !control.disabled);
    controls.forEach(control => { control.disabled = true; });
    let reply;
    try {
      reply = await api("learning/submit", {...scope, answer});
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
    if (!reply.attempt_id) {
      feedback.hidden = false;
      feedback.textContent = reply.verification_note || translate("请按题目要求填写答案。");
    } else {
      confirmed = field.value;
      draftCache.write(draftKey, null);
      if (reply.evidence === "pending-judge") await checkCourseAnswer(course, scope, reply.attempt_id, answer, task.prompt);
      else courseFeedback(course, scope, reply, answer, task.prompt);
    }
  };
  const showHint = async () => {
    const hint = await api("learning/hint", scope);
    feedback.hidden = false;
    feedback.textContent = hint.text || translate("没有更多提示，可以回看完整例子。");
  };
  actions(result, button("提交作答", submit, true), button("给我提示", showHint));
  actions(result, button("回看例子", () => readCourseExample(course,
    button("返回这道题", () => courseExercise(course, task, field.value, feedback.textContent)))));
}

async function checkCourseAnswer(course, scope, attemptId, answer, prompt, extra = "") {
  const pending = {task_id: scope.task_id, attempt_id: attemptId, answer, prompt, extra};
  // A provider failure must leave the saved answer on a screen where it can be checked later.
  const control = coursePending(course, pending);
  control.disabled = true;
  const supplement = result.querySelector("textarea");
  if (supplement) supplement.readOnly = true;
  let saved;
  try {
    saved = await api("learning/evaluate", {...scope, attempt_id: attemptId,
      ...(extra && {supporting_evidence: extra})});
  } finally {
    control.disabled = false;
    if (supplement) supplement.readOnly = false;
  }
  if (saved.review_status === "needs_evidence") {
    return coursePending(course, {...pending, reason: saved.reason, checks: saved.checks});
  }
  if (state.sessionKey) draftCache.write(state.sessionKey + ":answer:extra:" + attemptId, null);
  courseFeedback(course, scope, saved, answer, prompt);
}

function coursePending(course, pending) {
  courseFrame(course, course.unit.name, "模型批改");
  const {answer, reason, task_id, attempt_id} = pending;
  if (pending.prompt) result.append(inquiryText(pending.prompt, "exercise-prompt"));
  const draftKey = state.sessionKey ? state.sessionKey + ":answer:extra:" + attempt_id : "";
  result.append(node("p", "你的答案已保存。", "line-note"), inquiryText(answer, "learner-answer"));
  if (reason) result.append(gradingFeedback(pending));
  const extra = input("补充你的思路（可选）", result, field => {
    field.rows = 2;
    field.value = draftCache.read(draftKey) ?? pending.extra ?? "";
    field.addEventListener("input", () => draftCache.write(draftKey, field.value));
  }, "textarea");
  const check = button("核对答案", () => checkCourseAnswer(course,
    {session_id: course.sid, task_id}, attempt_id, answer, pending.prompt, extra.value.trim()), true);
  actions(result, check);
  return check;
}

function gradingFeedback(feedback) {
  const view = inquiryText(feedback.reason, "grading");
  for (const check of feedback.checks || []) {
    const [icon, style] = {
      correct: ["✓", "grade-good"], incorrect: ["✗", "grade-fix"],
      missing: ["?", "grade-check"], partial: ["?", "grade-check"]
    }[check.status];
    const row = node("div", "", style);
    row.append(node("strong", icon + " " + check.criterion), node("p", check.required ? "必做" : "补充", "review-label"),
      node("p", check.feedback));
    if (check.evidence) row.append(node("p", "作答原文", "review-label"), node("blockquote", check.evidence));
    view.append(row);
  }
  return view;
}

function courseFeedback(course, scope, feedback, answer, prompt) {
  const outcome = feedback.judge || feedback.result;
  const passed = outcome === "ok";
  courseFrame(course, course.unit.name, "作答反馈");
  const heading = passed ? "这题答对了" : outcome === "partial" ? "核心思路有了，再补充一下" : "这一点可以再试试";
  const card = node("div", "", "feedback-card");
  card.append(node("p", feedback.assurance === "model_review" ? "模型批改" : "作答反馈", "line-note"),
    node("h3", heading));
  if (prompt) card.append(inquiryText(prompt, "line-note"));
  card.append(inquiryText(answer, "learner-answer"));
  if (feedback.reason) card.append(gradingFeedback(feedback));
  else if (feedback.hint_level > 0 && passed) card.append(node("p", "下一题试着不看提示，核对自己能否独立完成。"));
  result.append(card);
  const more = node("div");
  const explain = button("查看本题解析", async () => {
    const solved = await api("learning/explain", scope);
    more.replaceChildren(inquiryText(solved.answer, "lesson-copy"));
    explain.hidden = true;
  });
  if (!passed) {
    actions(result, explain, button("换一道题练", () => coursePractice(course, scope.task_id), true));
  } else {
    result.append(node("p", "本次练习已通过。长期掌握仍以能力档案的独立作答和复测证据为准。", "line-note"));
    actions(result, button("继续学习", () => openCourse(course.sid), true), explain);
    actions(result, button("返回学习首页", () => showHome()));
  }
  actions(result, button("回看例子", () => readCourseExample(course,
    button("返回作答反馈", () => courseFeedback(course, scope, feedback, answer, prompt)))));
  result.append(more);
}
