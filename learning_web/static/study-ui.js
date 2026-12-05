"use strict";

let studyLocale = deviceStorage.getItem("study-locale") === "en" ? "en" : "zh";
const labelsEN = {
  "保存时会同时把所选语言应用到此页面。":"Saving also applies the selected language to this page.",
  "建议方式":"Suggested mode",
  "只从学习记录隐藏此问答。仍可在知识网络查找。继续？":"Hide only from study history? This question will still be available in the knowledge network.",
  "请先输入实际内容，不能只有空格。":"Enter a question or learning goal, not just spaces.",
  "输入已更新，请再次开始。":"Your input changed. Start again to use the updated text.",
  "返回讲解":"Back to explanation",
  "此记录已归档。追问只沿用原问题；引用上一条回答前请先恢复知识记录。":"This record is archived. Follow-ups use only the original question. Restore the record to use its previous answer.",
  "未能载入账号工作区":"Could not load your workspace",
  "账号服务暂时不可用。登录状态没有被清除，可以重试。":"The account service is temporarily unavailable. Your sign-in was not cleared; try again.",
  "重试连接工作区":"Retry loading your workspace",
  "昵称不能含隐藏控制字符。某些组合表情也含这些字符，请改用单个表情或文字。":"Display names cannot contain invisible control characters. Some joined emoji contain them; use an individual emoji or plain text.",
  "缩短课程目标":"Shorten your course goal",
  "这条提问可以继续阅读，但课程目标最多 3000 字符。请保留要学习的内容，删去不需要的背景。":"You can still read the original answer. Course goals are limited to 3,000 characters. Keep what you want to learn and remove unnecessary background.",
  "课程目标":"Course goal","以修改后的目标生成课程":"Generate from this revised goal","返回原讲解":"Return to the original explanation",
  "查看上次阶段检查":"Review the last stage check","上次阶段检查":"Last stage check","阶段检查通过。":"Stage check passed.",
  "前往补练":"Go to additional practice","需要重新核对":"Review needed","未通过":"Not passed","证据不足":"Insufficient evidence",
  "结课总结":"Course summary","确认结课":"Confirm course completion","返回课程":"Back to course",
  "这是只读结课预览，课程状态还没有变更。":"This is a read-only preview. Course status has not changed.",
  "课程已确认结课。":"Course completion confirmed.",
  "练习次数":"Practice attempts","正确次数":"Correct answers","独立做对":"Correct without hints","覆盖能力点":"Topics covered",
  "此阶段需由评审核对原始证据。文本模型不会读取原件，也不会自动判定通过。":"A reviewer must check the original evidence. The text model cannot read the file or pass this stage automatically.",
  "原始图片":"Original image","登记原始图片":"Register the original image","请先选择原始图片。":"Select an original image first.",
  "请选择不超过 1 MB 的 PNG、JPEG、GIF 或 WebP 原图。":"Choose a PNG, JPEG, GIF or WebP image up to 1 MB.",
  "PNG、JPEG、GIF 或 WebP，最大 1 MB。原件保存在当前工作区，供人工核对；不会发送给文本模型。":"PNG, JPEG, GIF or WebP, up to 1 MB. The file stays in this workspace for manual review and is not sent to the text model.",
  "原件已登记，尚未核对。把产物编号交给评审，通过 MCP 提交逐项观察。":"The file was registered but not reviewed. Give the evidence ID to the reviewer to submit observations through MCP.",
  "产物编号":"Evidence ID","此阶段也需要音频，请另通过 MCP 登记。":"This stage also needs audio. Register the original audio through MCP.",
  "请通过 MCP 登记原始音频，并提交逐项可核对的观察。":"Use MCP to register the original audio and submit observations for each criterion.",
  "已覆盖":"Covered","未覆盖":"Uncovered","独立测过":"Independently tested",
  "保持率基于本工作区已记录的知识接触。":"Retention uses recorded study exposures in this workspace.",
  "即时独立回忆":"Immediate independent recall","首次独立回忆":"First independent recall",
  "24 小时至 7 天":"24 hours to 7 days","7 至 30 天":"7 to 30 days","30 至 90 天":"30 to 90 days",
  "90 天以上":"90 days or more","暂无实测":"Unmeasured","预测保持率 · 暂无估计":"Predicted retention · no estimate",
  "已归档卡片的回忆记录":"Recall events for archived cards",
  "原自测资料":"Original quiz sources","原始摘录":"Original excerpt","添加原始摘录":"Add original excerpt","本页没有可选课程。":"No eligible courses on this page.","回到该知识点":"Return to this topic","会话":"Session","重新安排误结任务":"Requeue prematurely closed task","已重新安排，保留原记录。":"Requeued. Original record retained.",
  "请选择原资料重新创建自测。":"Select the original material to create a new quiz.",
  "等值卡片序号":"Equivalent card numbers","此附件已暂存。":"This attachment is already staged.",
  "提取内容不完整，原文件不会保存。":"This is a partial extract. The original file is not stored.",
  "Word 批注未导入，请对照原件。":"Word comments were not imported. Check the original file.",
  "也可拖入文件":"Or drop files here",
  "最多 3 份，每份 1 MB。支持文本、表格文本和 Word DOCX。可预览摘录并保存到资料库。":"Up to 3 files, 1 MB each. Text, CSV/TSV and Word DOCX are supported. You can preview and save excerpts.",
  "最多 3 份，每份 1 MB。支持文本、表格文本、Word DOCX 和文字 PDF。可预览摘录并保存到资料库。":"Up to 3 files, 1 MB each. Text, CSV/TSV, Word DOCX and searchable PDF are supported. You can preview and save excerpts.",
  "摘录超过 3000 字符，原文未裁剪。请缩短或分段后再提交。":"The excerpt exceeds 3,000 characters. Nothing was cut. Shorten or split it before submitting.",
  "文件已暂存，会用于本次学习。":"Files are staged for this study activity.",
  "此工作区未启用 PDF 文本提取。":"PDF text extraction is unavailable in this workspace.",
  "不支持此文件类型。":"This file type is not supported.",
  "文件应为 1 字节至 1 MB":"The file must be between 1 byte and 1 MB.",
  "文件名最多 120 个字符":"File names can be up to 120 characters.",
  "请先连接工作区再添加文件":"Connect your workspace before adding files.",
  "正在读取":"Reading file",
  "正在保存…":"Saving…",
  "暂存区最多保留 3 份资料。":"You can stage up to 3 files.",
  "暂存区已满":"The attachment area is full.",
  "无法读取文件":"Unable to read the file.",
  "文件编码无法识别，请明确选择编码或另存为 UTF-8。":"The encoding could not be identified. Choose it explicitly or save the file as UTF-8.",
  "文本或表格文件编码":"Text or spreadsheet encoding",
  "默认（表格自动识别 Unicode）":"Default (automatically detect Unicode for spreadsheets)",
  "正文已完整替换，不再沿用原文件的提取提示":"This is a complete replacement. Do not carry over the original file's extraction notices.",
  "同一份资料只能选择一个版本用于课程。":"Select one version of a material per course.",
  "正在恢复已选资料版本，恢复后即可提交。":"Restoring selected material revisions. Wait before submitting.",
  "部分已选资料版本暂不可用。仍保留原引用，可重试或明确不使用。":"Some selected revisions are unavailable. The original references were kept; retry or choose to continue without them.",
  "重试恢复资料版本":"Retry loading revisions",
  "已截取前 3000 字。":"Only the first 3,000 characters were extracted.",
  "只读取 PDF 的前 12 页。":"Only the first 12 PDF pages were read.",
  "只保存前 3000 字的摘录。":"Only the first 3,000 characters will be saved.",
  "只保存已读取的前 12 页以内内容。":"Only text extracted from up to 12 pages will be saved.",
  "将此历史版本设为当前版本？其他版本仍会保留。":"Make this historical version current? Other versions will be retained.",
  "停止后无法继续该计划。如需稍后恢复，请选择暂停。确认停止？":"Stopping is permanent for this plan. To resume later, choose Pause. Stop now?",
  "请先交卷或结束当前测评，再导出资料。":"Submit or end the active assessment before exporting.",
  "操作频繁，请按提示稍后再试。":"Too many operations. Please retry in a moment.",
  "账号服务暂时繁忙，请稍后再试。":"The account service is temporarily busy. Try again shortly.",
  "下载结构化学习记录":"Download structured learning records","下载账号资料快照":"Download account snapshot",
  "已恢复本标签页的答案，尚未同步到服务器。":"Answers recovered from this tab. They are not synced to the server yet.",
  "服务器已更新或时间已到。请核对显示的服务器答案。":"The server draft changed or the deadline passed. Review the displayed server answers.",
  "这个当地时间不存在，请换一个日期。":"This local time does not exist. Choose another date.",
  "资料超过在线导出上限，请联系维护者。":"This export exceeds the online limit. Contact the administrator.",
  "导出结构化学习记录":"Export structured learning records",
  "结构化导出包含课程、测评及资料库记录。登录凭据和原始附件除外。":"Structured exports include courses, assessments and material records. Sign-in credentials and original attachments are excluded.",
  "正在确认草稿可在本标签页恢复…":"Checking whether this draft can be restored in this tab…",
  "可在本标签页恢复草稿。":"This draft can be restored in this tab.",
  "草稿仅保留在当前页面，刷新前请复制需要的内容。":"This draft stays on this page. Copy anything you need before reloading.",
  "每条摘录最多 3000 字符。较长资料可分段添加。":"Each excerpt can contain up to 3,000 characters. Split longer material into excerpts.",
  "数学 · 微积分基础":"Mathematics · Calculus foundations",
  "物理 · 力学基础":"Physics · Mechanics foundations",
  "英语 · 基础语法":"English · Grammar foundations",
  "额外专项":"Additional topic assessment","剩余时间":"Time remaining","开始时间":"Started at",
  "补练辅助及证据不足项":"Retry assisted and inconclusive items","选择":"Select",
  "正在准备自测":"Preparing the quiz","作答后才会显示答案。":"Answers appear after you respond.",
  "用原设置重试":"Retry with the same settings","查看更早复测":"Earlier retests",
  "使用的资料版本":"Material version used","未声明独立完成":"No independence declaration",
  "调整今日预算":"Edit today's budget","当前生效预算":"Current budget","更多操作":"More actions",
  "请在标示范围内填写整数预算。":"Use whole numbers within the listed limits.",
  "账号与隐私":"Account and privacy","个人资料":"Profile","昵称":"Display name","语言":"Language",
  "时区（IANA）":"Time zone (IANA)","敏感草稿":"Sensitive drafts","仅在当前页面会话中使用":"Keep in this page session",
  "允许同标签恢复，最长 30 分钟":"Allow same-tab recovery for up to 30 minutes",
  "模型服务会收到当前问题及你选择使用的资料。昵称和登录信息不用于生成。":"The model receives your question and selected materials. Display names and login details are excluded.",
  "保存设置":"Save settings","登录会话":"Sign-in sessions","当前会话":"Current session","撤销这个会话":"Revoke this session",
  "请输入当前密码":"Enter your current password","无法完成账号操作":"Unable to complete the account action",
  "设置已更新，请重新打开":"Settings changed. Reopen this page.",
  "查看账号数据导出":"View account data export","撤回删除请求":"Withdraw deletion request","提交账号删除请求":"Request account deletion",
  "下载账号资料":"Download account data",
  "提交人工处理的账号删除请求？":"Submit an account deletion request for manual processing?",
  "删除请求待维护者处理，可以撤回。":"Your request is pending administrator review. You can withdraw it.",
  "未提交作答在本标签页保留最多 30 分钟。":"Unsubmitted answers stay in this tab for up to 30 minutes.",
  "未提交作答仅保留在当前页面会话。可在账号与隐私中启用刷新恢复。":"Unsubmitted answers stay in this page session. Enable same-tab recovery in Account and privacy.",
  "此版本保存的是前 3000 字摘录。":"This version contains only the first 3,000 characters.",
  "此版本资料仅来自 PDF 前 12 页以内。":"This version contains text from up to the first 12 PDF pages.",
  "允许同一标签页恢复粘贴摘录，最长 30 分钟":"Restore pasted excerpts in this tab for up to 30 minutes",
  "请输入有效的时区，例如 Asia/Kuala_Lumpur。":"Enter an IANA time zone such as Asia/Kuala_Lumpur.",
  "快速导出包含账号资料及有限的学习记录，每类最多 100 条。":"Quick export includes profile data and a limited study snapshot, up to 100 entries per category.",
  "部分 Word 公式无法完整提取，请对照原文件。":"Some Word equations could not be fully extracted. Check the original file.",
  "部分 Word 注释或多层表格未完整提取，请对照原文件。":"Some Word notes or deeply nested tables were omitted. Check the original file.",
  "继续未交试卷":"Resume unfinished exam","核对已到期试卷":"Review expired exam","试卷截止":"Exam deadline",
  "题目或评分争议的具体原因":"Reason for disputing the question or score","提交复核申请":"Request a review",
  "不限时":"Untimed","10 分钟":"10 minutes","20 分钟":"20 minutes","作答时限":"Time limit",
  "你的选择":"Your choice","正确选项":"Correct choice","返回首页":"Back to home",
  "进行中":"In progress","暂未判分":"No graded answers yet","回忆题量须为 1 到 200 的整数。":"Choose a whole number from 1 to 200.",
  "请填写回忆答案，或明确选择跳过":"Enter an answer or explicitly skip this item.",
  "目标已变更。仍要保留之前采用的候选待办？":"The goal has changed. Keep the previously suggested tasks?",
  "主观疲劳":"Reported fatigue","上一页":"Previous page","带此版本追问":"Use this revision in a follow-up",
  "该资料版本当前不可用于追问。":"This revision is currently unavailable for follow-up.",
  "单次学习时长须为 5 到 240 分钟的整数。":"Enter a whole number from 5 to 240 minutes.",
  "已恢复未保存的资料草稿。":"Your unsaved resource draft was restored.",
  "放弃未保存的修改":"Discard unsaved changes",
  "放弃未保存的资料草稿？":"Discard this unsaved resource draft?",
  "第 {N} 行需要用 Tab 分隔问题和答案。":"Line {N} must contain a question and answer separated by a tab.",
  "每项预计时间须为至少 1 分钟的整数。":"Each estimate must be a whole number of at least one minute.",
  "有些答案还未保存到服务器。仍要离开并放弃这些修改？":"Some answers have not reached the server. Leave and discard those changes?",
  "已作答 {done} 道，共 {total} 道":"{done} answered out of {total}",
  "继续这轮复测":"Resume this retest",
  "归档这份资料？可以从归档列表恢复。":"Archive this resource? You can restore it from the archive list.",
  "听写由浏览器的语音服务处理。请勿口述敏感资料。":"Dictation is handled by your browser’s speech service. Avoid speaking sensitive information.",
  "剩余一分钟。":"One minute remaining.","剩余五分钟。":"Five minutes remaining.",
  "时间已到。请检查服务器保存的答案后交卷。":"Time is up. Check the answers saved on the server before submitting.",
  "默认只在当前页面使用摘录。刷新后需要重新选择附件。":"Pasted notes stay in this page by default. Select attachments again after refreshing.",
  "刷新后需要重新选择附件":"Select attachments again after refreshing",
  "上次的摘录未缓存。请重新粘贴，或明确不再使用。":"Paste the missing notes again or choose to continue without them.",
  "不使用缺少的资料":"Continue without missing materials", "返回上一级问题":"Back to parent question",
  "保留原引用":"Using the original version", "查看两个版本":"Compare both versions", "改用新版":"Use newer version",
  "本草案引用版本":"Material versions in this draft", "只重试首练":"Retry first exercise only",
  "课程结构已保存，首练待核验。可只重试首练。":"The outline is saved. Retry the first exercise separately.",
  "只保存前 3000 字的摘录。":"Only the first 3,000 characters will be saved.",
  "只保存已读取的前 12 页以内内容。":"Only content extracted from the first 12 pages will be saved.",
  "保存摘录到资料库":"Save excerpt to materials", "用此版本提问":"Ask about this version",
  "已交卷记录":"Submitted exams", "查看已交卷":"View submitted exams", "还没有已交卷记录。":"No submitted exams yet.",
  "返回测评":"Back to exams", "草稿已合并，尚未保存":"Drafts merged. Save to keep your changes.",
  "旧记录时区未知":"Legacy time zone unknown", "原题复测":"Original-question retake", "变式复测":"New-scenario retake",
  "按原题核对 · 1 题":"Check original problem · 1 question", "未答":"Unanswered",
  "目标或领域已变更，请重新生成候选。":"The goal or subject changed. Generate suggestions again.",
  "本次练习已通过。长期掌握仍以能力档案的独立作答和复测证据为准。":"You passed this exercise. Long-term mastery uses independent work and retest evidence.",
  "此方法步骤需要你提供一题独立变式。请写出题面、变更条件和独立作答。提交只记录过程，仍需核对。":"Bring a new problem, state what changed, and submit your independent work. The submission still needs review.",
  "你选择的变式题面":"Your chosen variant problem",
  "记忆工作台":"Recall workspace", "导入记忆项":"Import flashcards", "记忆主题":"Deck title",
  "粘贴资料或卡片":"Paste notes or flashcards", "候选数量":"Number of suggestions",
  "待确认的卡片":"Cards to review", "每行：问题 [Tab] 答案 [Tab] 类型 [Tab] 分组 [Tab] 提示":"One line per card: question [Tab] answer [Tab] type [Tab] group [Tab] hint",
  "每行用 Tab 分隔问题和答案":"Separate each question and answer with a tab",
  "默认答案匹配":"Default answer matching", "常规":"Standard", "区分大小写和符号（标识符、公式）":"Case- and symbol-sensitive",
  "从资料提取候选卡":"Suggest flashcards", "确认导入":"Import confirmed cards", "候选记忆卡":"Suggested flashcards",
  "追加候选":"Append suggestions", "替换现有编辑":"Replace current edits",
  "用新候选替换已编辑的卡片？":"Replace your edited cards with these suggestions?",
  "重复卡只导入一次，是否继续？":"Duplicates will be imported once. Continue?", "有效记忆卡":"Imported cards",
  "学习范围":"Study selection", "全部记忆项":"All cards", "本轮项目上限":"Maximum cards this round",
  "初学与主动回忆":"Learn and recall", "重练错项":"Retry missed cards", "乱序测试":"Shuffle and test",
  "复习到期项":"Review due cards", "查看回忆结果":"View recall results", "管理记忆项":"Manage flashcards",
  "新问题":"New question", "新答案（留空保留旧答案）":"New answer (blank keeps current answer)",
  "记忆类型":"Card type", "严格匹配":"Exact match", "填空":"Fill in the blank", "双向":"Bidirectional", "开放回忆":"Open-ended recall",
  "另存内容修订":"Save as a new revision", "合并重复项":"Merge duplicate", "并入的重复项":"Merge into",
  "归档这张卡？可以从管理列表恢复。":"Archive this card? You can restore it from the management list.",
  "归档":"Archive", "恢复记忆卡":"Restore flashcard", "继续本轮回忆":"Resume this round", "回忆结果":"Recall results",
  "本轮回忆":"This round", "累计回忆统计":"Cumulative recall", "已处理":"Completed", "返回记忆工作台":"Back to recall workspace",
  "提交回忆":"Submit recall", "显示提示":"Show hint", "显示答案":"Show answer", "跳过":"Skip", "结束本轮":"End this round",
  "继续":"Continue", "独立答对":"Correct without help", "本次未通过":"Incorrect", "等待复核":"Awaiting review",
  "修改密码":"Change password","退出登录":"Sign out","退出所有设备":"Sign out all devices",
  "当前密码":"Current password","新密码":"New password","确认":"Confirm",
  "密码已修改，其他设备已退出。":"Password changed. Other devices were signed out.",
  "当前密码不正确或登录已过期。":"The current password is incorrect or the session expired.",
  "请使用不同且不易猜测的 8 字符以上密码。":"Choose a different, hard-to-guess password of at least 8 characters.",
  "再次输入新密码":"Confirm new password", "两次输入的密码不一致。":"The new passwords do not match.",
  "加载更早的记录":"Load earlier history", "查看上次反馈":"View latest feedback",
  "上次作答反馈":"Latest feedback", "还没有可查看的批改记录。":"There is no saved feedback yet.",
  "现有证据不足":"Insufficient evidence", "查看作答证据":"View submitted evidence",
  "视频搜索关键词":"Video search keywords", "即将发送":"Keywords to share",
  "输入准备发送给视频平台的关键词。请勿包含姓名、编号或私有资料。":"Enter the keywords to share with the video search service. Leave out names, identifiers and private notes.",
  "选择自测题量":"Choose quiz length", "快速 · 1 题":"Quick · 1 question", "标准 · 3 题":"Standard · 3 questions",
  "选择题量并开始":"Choose a quiz length",
  "本次复测 · 新情境":"Current retake · New context", "生成变式题":"Generate new scenarios",
  "变式用于练习，暂不计入独立掌握度。":"These new scenarios are for practice. They do not count as independent mastery.",
  "开始正式自测":"Start scored self-check", "正式自测会判分并保存结果。":"The scored self-check saves your result.",
  "课程复测":"Course retest", "查看课程复测":"View course retest", "返回能力档案":"Back to progress",
  "打开节点讲解":"Open lesson", "打开节点练习":"Open lesson practice",
  "该知识点当前没有已开放的复测。可查看讲解或返回能力档案。":"No retest is available for this topic. Open the lesson or return to progress.",
  "个人能力档案":"Learning progress", "设置学习偏好":"Learning preferences", "返回该课程":"Back to this course",
  "请核对以下步骤":"Review these steps","奇数子列极限":"Odd subsequence limit","偶数子列极限":"Even subsequence limit",
  "数列有界":"Boundedness","子列定理":"Subsequence rule","最终结论":"Conclusion",
  "开始新情境迁移":"Start applying in a new context","生成迁移题":"Generate transfer exercise",
  "先完成延迟复测，再进行新情境迁移。":"Complete the delayed review before applying the skill in a new context.",
  "查看证据与补练建议":"Evidence and next steps", "用课程术语卡回忆":"Recall lesson terms",
  "未评估":"Not assessed", "初步证据":"Initial evidence", "可独立作答":"Independent practice",
  "延迟复测通过":"Delayed retest passed", "新情境迁移通过":"Transfer passed",
  "有证据":"Verified", "有反证":"Incorrect response observed", "部分覆盖":"Partial evidence",
  "证据已过期":"Evidence expired", "待验证":"Unverified", "主动回忆":"Recall", "概念理解":"Understanding",
  "闭卷回忆本课术语，先补尚未覆盖或答错的术语。":"Recall missing or incorrect terms without notes.",
  "用自己的话解释原理、适用条件和反例，再核对依据。":"Explain the principle, its conditions and an exception in your own words.",
  "选不同题型的未见题，在没有提示的情况下独立完成。":"Try a new problem type without hints.",
  "在不同情境中应用同一方法，并说明哪些条件改变了。":"Apply the method in another context and explain which conditions changed.",
  "间隔一段时间后复测，记录最近一次复看或练习的时间。":"Retest after a delay and record when you last studied this.",
  "独立应用":"Application", "迁移":"Transfer", "延迟保持":"Retention",
  "新建候选计划":"New practice plan", "计划名称":"Plan name", "实践领域":"Practice area",
  "周期目标或调整说明":"Cycle goal or adjustment", "首个任务日期":"First task date",
  "每天的实践任务（每行一项）":"Practice tasks, one per line", "每项预计分钟":"Minutes per task",
  "休息与停止条件":"When to rest or stop", "生成候选待办":"Suggest tasks", "候选待办":"Suggested tasks",
  "采用候选待办":"Use suggested tasks", "保存计划":"Save plan", "请填写周期目标":"Enter a goal for this cycle",
  "请填写实践领域":"Enter a practice area", "请选择首个任务日期":"Choose the first task date",
  "每项至少 1 分钟":"Allow at least one minute per task", "请填写至少一项实践任务":"Enter at least one task",
  "根据实际状态安排休息，必要时取消":"Rest as needed and cancel if appropriate",
  "记录已完成活动与当天条件":"Record the completed activity and its conditions",
  "观察恢复并记录主观感受":"Observe recovery and record how it felt",
  "复盘日志，标记不确定因素与需要进一步评估的情况":"Review the log and flag uncertainties for follow-up",
  "记录实际活动和恢复情况":"Record activity and recovery", "比较记录并复盘影响因素":"Compare records and review contributing factors",
  "新增资料":"Add material", "资料名称":"Title", "资料正文":"Content", "保存资料":"Save material",
  "恢复资料":"Restore material", "归档资料":"Archive material", "查看资料版本":"Version history",
  "资料历史版本":"Material versions", "与当前版本比较":"Compare with current version", "比较资料版本":"Compare versions",
  "恢复为新版本":"Restore as a new version", "返回资料库":"Back to materials", "版本":"Version",
  "隐藏归档":"Hide archived", "含归档资料":"Include archived", "未保存历史标题":"Historical title unavailable",
  "从此版本制卡":"Create cards from this version", "下一页":"Next page",
  "已归档":"Archived", "实际活动":"Actual activity", "实际分钟":"Actual minutes",
  "恢复观察":"Recovery notes", "当天条件":"Conditions", "实际表现（没有量测可留空）":"Measured performance (optional)",
  "主观疲劳 0–10":"Perceived fatigue (0–10)", "记录实际完成":"Log as completed", "记录未完成":"Log as missed",
  "周期复盘":"Cycle review", "提交周期复盘":"Submit cycle review", "调整记录":"Change history",
  "进行中":"Active", "已暂停":"Paused", "已停止":"Stopped", "暂停计划":"Pause plan", "停止计划":"Stop plan",
  "恢复计划":"Resume plan", "确认后开始周期":"Confirm and start cycle", "已由调整替换":"Replaced by an adjustment",
  "这次未生成可用的首练。学习目标已保留，可以调整或重试。":"The first exercise did not pass review. Your goal is saved. Adjust it or try again.",
  "尝试过于频繁，请稍后再试。":"Too many attempts. Try again later.",
  "暂时无法完成，请稍后重试。":"This could not be completed. Try again later.",
  "连接中断。请稍后重试同一操作。":"Connection interrupted. Retry the same action later.",
  "服务繁忙，请稍后重试同一操作。":"The service is busy. Retry the same action later.",
  "未提交的作答可在本标签页刷新后继续。":"Unsubmitted answers can be resumed after a reload in this tab.",
  "本次发送的资料":"Materials sent with this question", "带上资料开始新问题":"Start a new question with these materials",
  "临时资料只用于本题。":"Temporary materials apply to this question.", "移除":"Remove",
  "查看参考解析":"View worked solution", "模型批改":"AI grading",
  "追问将沿用原问题，略去上一条回答。":"The follow-up uses the original question and omits the previous answer.",
  "主导航":"Main navigation","语音语言":"Dictation language","学习内容":"Learning content",
  "原始提问":"Original question","继续探索":"Explore a branch","先答一道题":"Try one question",
  "参考解析":"Worked solution","核对我的答案":"Check my answer","直接看解析":"Show solution",
  "请先填写答案":"Enter an answer first","查看结果":"See results","课程草案":"Course draft",
  "已开始课程":"Started course","单次回答":"Single answer","自测":"Self-test","继续草案":"Resume draft",
  "放弃草案":"Discard draft","开始第一节":"Start the first lesson",
  "放弃这份草案？未开始的课程和本次草案设置将从学习记录移除。":"Discard this draft? The unstarted course and its draft settings will be removed from your history.",
  "知识点":"Key concepts","学习提醒":"Study reminder","核心思路有了，再补充一下":"You have part of the idea. Here’s what to add.","这一点可以再试试":"Let’s revisit this point","查看首次作答":"See first attempt","再测一次":"Try again","不限":"Unlimited",
  "设置":"Settings","学习方式":"Mode","开始":"Start","解释与示例":"Explanation and example",
  "从一个问题开始。先读懂，再用一道题检验。":"Start with a question. Learn the basics, then try one exercise.",
  "例如，我想从零学会数据库":"For example, I want to learn databases from scratch",
  "例如，数据库和电子表格有什么区别？":"For example, how is a database different from a spreadsheet?",
  "例如，我想学会用电子表格记录开支":"For example, track expenses in a spreadsheet",
  "例如，我想记住数据库的基础概念":"For example, review basic database concepts",
  "解释这个问题":"Explain","开始复习":"Start review","开始听写":"Start dictation",
  "问题或学习目标":"Question or learning goal","课程目录":"Course outline","当前学习":"Current lesson",
  "课程设置":"Course settings","返回学习":"Return to lesson","复习选择题":"Review quiz",
  "学习方法与资料":"Learning method and materials","调整后续路径":"Adjust the remaining path",
  "下次复测":"Next review","基础概念":"The basics","完整示范":"Worked example","练习":"Practice",
  "复测":"Review","换个例子讲":"Explain with a new example","另一种解释":"Another explanation","阶段检查":"Milestone check","作答反馈":"Feedback","看完整例子":"See a worked example",
  "本节还没有讲解。先补上基础和完整例子，再开始练习。":"This lesson needs a foundation and worked example before practice.",
  "准备本节讲解":"Prepare the lesson","回看基础":"Review the basics","回看例子":"Revisit the example",
  "做一道练习":"Try one exercise","开始练习":"Start practice","给我提示":"Show a hint",
  "你的答案":"Your answer","提交作答":"Submit answer","你的答案已保存。":"Your answer has been saved.",
  "补充你的思路（可选）":"Add your reasoning (optional)","核对答案":"Check answer",
  "这题答对了":"Correct","答对了一部分":"Partly correct","这题还没答对":"This answer needs another look",
  "查看本题解析":"See the solution","返回这道题":"Return to this question","返回练习":"Return to practice",
  "做一道新题":"Try a new question","换一道题练":"Practise with a different question",
  "返回作答反馈":"Return to feedback","重试生成":"Try generating again","没有更多提示，可以回看完整例子。":"No further hints. Revisit the worked example.",
  "下一题试着不看提示，核对自己能否独立完成。":"Try the next question independently.",
  "继续追问":"Ask a follow-up","你在哪一步卡住了？":"Which step is unclear?","提交追问":"Ask",
  "复习与资料":"Review and resources","请按题目要求填写答案。":"Use the response format requested by the question.",
  "查看结课":"Check course completion","课程已确认结课。":"Course completion confirmed.",
  "请先完成复核。":"Please complete the remaining review first.",
  "今天的学习时间已用完。下次可以从这里继续。":"Your study time for today is up. You can resume here.",
  "当前没有待做内容，可以查看课程目录。":"There is nothing due. You can browse the course outline.",

  "学习助手":"Learning Assistant","学习记录":"History","连接工作区":"Connect workspace","取消":"Cancel","连接":"Connect",
  "工作区访问令牌":"Workspace access token","今天想学什么？":"What would you like to learn?",
  "自动":"Auto","识别需求":"Choose a mode","了解":"Understand","单题解答":"One question","探索":"Explore",
  "主题与分支":"Related topics","学会":"Learn","课程与练习":"Learning path","记住":"Review","选择题自测":"Multiple-choice quiz",
  "识别学习方式":"Choose a learning mode","回答问题":"Answer","展开探索":"Explore","规划课程":"Create path",
  "生成选择题":"Create quiz","专项复习":"Review quiz","学习资料":"Study materials","粘贴摘录":"Paste notes",
  "选择文件":"Select files","也可拖入文件":"Or drop files","更多工具":"More tools","今日学习":"Today",
  "旧记忆工具":"Flashcard tools","周期实践":"Recurring practice","知识网络":"Knowledge network","学习资料库":"Materials library","能力档案":"Progress",
  "最近学习":"Recent study","刷新":"Refresh","模型用量":"Model usage","查看":"View","深色":"Dark","浅色":"Light",
  "删除":"Delete","从学习记录删除这条记录？":"Remove this from study history?","还没有学习记录":"No study history yet",
  "翻译已保存的讲解":"Translate saved explanation","返回记录":"Back to record","返回学习首页":"Back to home","继续学习":"Continue learning","上一步":"Back","下一步":"Next",
  "生成学习路径":"Create learning path","相关视频":"Related videos","按当前主题查找视频":"Find videos for this topic",
  "打开 YouTube 搜索":"Search YouTube","打开 Bilibili 搜索":"Search Bilibili",
  "播放平台会按关键词显示最新结果。":"The video platform returns current results for your search.",
  "课程预览":"Path preview","开始学习":"Start learning","调整学习起点":"Adjust starting point","重新生成草案":"Regenerate draft",
  "可编辑识别文字，再提交。":"Edit the transcript before submitting.","键盘听写":"Keyboard dictation",
  "例如，数据库是什么？":"For example, what is a database?","获取答案":"Get answer",
  "查看探索方向":"Explore the topic","设置学习目标":"Create path",
  "根据问题生成选择题，答后查看解析。":"Generate a multiple-choice quiz and get explanations.",
  "输入一个问题、学习目标或想记住的内容":"Enter a question, goal, or topic",
  "例如，通货膨胀和价格上涨有什么区别？":"For example, what is inflation?",
  "例如，深入探索城市交通拥堵的原因":"For example, explore traffic congestion",
  "例如，我想学会用电子表格记录月度开支":"For example, learn to track expenses in a spreadsheet",
  "直接回答一个具体问题，给出简短解释。":"Get a short explanation of a specific question.",
  "先梳理主题和关联，再沿原理、应用或其他方向追问。":"Explore the topic, its principles, and practical uses.",
  "从已有基础出发，生成分阶段路径，安排练习和验收。":"Create a learning path with exercises and checkpoints.",
  "下一题":"Next question","重新查看解析":"Review answers","复习完成":"Review complete","正确":"Correct",
  "开始 3 题自测":"Start a 3-question self-check","首次作答":"First attempt",
  "本次复测 · 重复练习":"Current retry · repeat practice","继续复测":"Resume retry",
  "原题复习，不计入独立掌握度。":"Review of previously seen questions. It does not count as independent mastery.",
  "复测记录":"Retake history","较早记录，时间未知":"Earlier retake, date unavailable",
  "旧题已纠正，原作答保留，该题不计分。":"This question was corrected. Your original choice is retained and this item is unscored.",
  "原作答":"Original choice","勘误说明":"Correction note","重做这组变式":"Retry these variants",
  "答案单位":"Answer unit","填写最终数值":"Enter the final number",
  "必做":"Required","补充":"Optional","作答原文":"Quoted answer",
  "这道练习没能生成。可以重试，或回看例子。":"The exercise could not be generated. Try again or revisit the example.",
  "临时资料仅供本次草案生成，刷新后如需使用请重新选择。":"Temporary materials are used for this draft only. Select them again after reloading.",
  "临时资料已清除。重新生成前可从首页重选，或在学习起点选择资料库版本。":"Temporary materials were cleared. Select them again on the home page or select saved materials before regenerating.",
  "从草案清除临时资料":"Remove temporary draft materials",
  "临时资料已从后续生成中清除。":"Future drafts will omit these temporary materials.",
  "资料版本已变化，请调整学习起点并重新选择资料。":"A saved source changed. Reopen the course setup and select it again.",
  "随堂自查，不计入掌握度。":"This inline self-check does not affect mastery.",
  "再看看解析":"Read the explanation","语音输入":"Dictate","停止语音":"Stop dictation",
  "可点输入框并使用手机键盘上的麦克风。":"Tap the field and use the microphone on your phone keyboard.",
  "正在听，请说话。":"Listening…","处理中…":"Working…","已取消等待。":"Stopped waiting.","当前浏览器语音识别失败。":"Browser dictation failed.",
  "先允许麦克风权限，或改用键盘听写。":"Allow microphone access or use keyboard dictation.",
  "输入相关的知识、例题或笔记":"Add notes, examples, or background",
  "例如，二细和三细有什么区别？":"For example, what is a database?",
  "根据输入选择了解、探索、学会或记住。意图不明确时由你决定。":"We choose a mode from your question. You can choose when it is ambiguous.",
  "基于一个主题逐步探索。":"Explore one topic step by step.",
  "选择这次学习方式":"Choose a learning mode","探索 · 主题导览":"Explore · Topic guide","了解 · 单题解答":"Understand · One answer",
  "模型回答 · 来源未核验":"AI explanation · sources not independently checked",
  "探索相关方向":"Explore related topics","选择一个方向继续探索":"Choose a direction",
  "也可以提出自己的问题":"Or ask a follow-up question","沿此分支追问":"Ask a follow-up","关联类型":"Relationship",
  "继续课程草案":"Resume path draft","继续上次操作":"Resume","放弃本地草案":"Discard draft",
  "开始或继续节点训练":"Continue this lesson","生成本次新题":"Create an exercise","先看讲解":"Read the lesson",
  "独立尝试":"Try on your own","记录我的回忆":"Submit recall","核对最新作答":"Check latest answer",
  "看完整讲解":"Read full explanation","再给一点提示":"Show a hint","跳过讲解去练习":"Skip to practice",
  "返回已交卷记录":"Back to submitted papers",
  "本卷全部题目已作废 · 证据不足":"All questions voided · Insufficient evidence",
  "第 {N} 题":"Question {N}","申请复核":"Review requested","已作废":"Voided","维持原判":"Original grade upheld",
  "使用过帮助":"Used assistance","自报独立完成":"Reported independent work",
  "请选择作答时限":"Select a time limit",
  "开始后暂停工作区辅导。限时卷到期后只核对已保存答案。":"Starting pauses workspace coaching. When time runs out, only saved answers are reviewed.",
  "开始作答":"Start answering","中止此卷并返回课程":"Abort paper and return to course",
  "已加载服务器草稿":"Server draft loaded","核对到期交卷内容":"Review saved answers for submission",
  "正在保存…":"Saving…","草稿已保存":"Draft saved","有新修改尚未保存":"Unsaved changes",
  "草稿已与服务器同步":"Draft synced","已到作答截止时间":"The deadline has passed",
  "本标签页和服务器的草稿有冲突。请先核对服务器草稿。":"This tab's draft conflicts with the server draft. Review the server draft first.",
  "第 {N} 题在两处同时修改。保留这些题的本地答案，其余自动合并？取消可继续核对现有草稿。":
    "Both copies changed questions {N}. Keep this tab's answers for those questions and merge the others? Cancel to review without merging.",
  "还有 {N} 道未答题。确认交卷？":"There are {N} unanswered questions. Submit anyway?",
  "中止后这份试卷将关闭。继续吗？":"Aborting will close this paper. Continue?",
  "独立专项测评":"Independent assessment","视频与主动回忆":"Video and recall","直接进入文字活动":"Continue with text"
};

Object.assign(labelsEN, {
  "近期已查看答案，本次不计独立回忆": "The answer was recently shown. This attempt does not count as independent recall.",
  "实际日期（留空则记录现在）": "Actual date (leave empty to record now)",
  "实际时间": "Actual time",
  "将这项实践记为未完成？": "Mark this practice task as missed?",
  "可复制的未保存修改": "Unsaved changes you can copy",
  "你的未保存标题": "Your unsaved title",
  "来源路径已变更": "The original path has changed",
  "此节点暂不可练习": "Practice is not available for this topic yet",
  "本节点目前没有匹配的视频，可以继续文字学习。": "There is no matching video for this topic. You can continue with the text lesson.",
  "列数不匹配": "Column count mismatch",
  "服务器已记录的选项": "Option already recorded by the server",
  "其他页面已提交。你的这次选择未记录": "Another page submitted first. Your choice here was not saved",
  "计划时间未到，不能记为未完成。": "The scheduled time has not arrived. You cannot mark this task missed yet.",
  "从记录隐藏": "Hide from study history",
  "只从学习记录隐藏此项。课程和能力证据仍会保留。继续？": "Hide this item from study history? The course and evidence will be retained.",
  "第 {N} 行的类型须为常规、填空、双向、开放回忆或严格。": "Line {N}: use front_back, cloze, bidirectional, open, or strict.",
  "当前范围没有可开始此模式的记忆项。": "There are no eligible memory items for this mode.",
  "保存草稿": "Save draft",
  "核对服务器草稿": "Review server draft",
  "交卷并查看复盘": "Submit exam and review results",
  "时间已到。请检查服务器保存的答案后交卷。": "Time is up. Review the saved server answers before submitting.",
  "作答暂存在此页面，刷新可能丢失。": "The answer is only in this page. Reloading may discard it.",
  "已载入未提交草稿。刷新前请确认保存状态。": "Unsubmitted draft loaded. Check its save status before reloading.",
  "正在保存本标签页的草稿…": "Saving the draft in this tab…",
  "草稿已保存在本标签页，尚未提交。": "Draft saved in this tab. It has not been submitted.",
  "我独立完成了本卷（自报）": "I completed this exam independently (self-reported)",
  "独立声明只在本标签页恢复。": "The independence declaration is restored only in this tab.",
  "核对到期交卷内容": "Review the expired exam",
  "将提交的服务器答案": "Server answers that will be submitted",
  "服务器保存": "Saved on the server",
  "未同步，不会提交": "Not synced and will not be submitted",
  "确认提交此服务器版本": "Submit this server version",
  "该记忆项已不可回忆": "This item is no longer available",
  "已跳过此项，先前成绩保留。": "This item was skipped. Earlier results were kept.",
  "失效后跳过": "Skipped as unavailable",
  "资料已有新版本。当前版本和你的草稿分别保留。": "A newer version exists. The current version and your draft are kept separately.",
  "你的未保存草稿": "Your unsaved draft",
  "把草稿载入编辑器": "Load draft into the editor",
  "放弃此冲突草稿": "Discard this conflicting draft",
  "请先处理与新版本冲突的草稿。": "Resolve the conflicting draft before saving.",
  "已省略 Word 隐藏文字。": "Word hidden text was omitted.",
  "部分字体符号请对照 Word 原件。": "Check the original Word file for font-specific symbols.",
  "Word 超链接地址请查原件。": "Check the original Word file for hyperlink destinations.",
  "多栏 PDF 的摘录顺序可能不同，请对照原件。": "Check the original PDF for the reading order of multiple columns."
});

function translate(text) {
  return studyLocale === "en" ? labelsEN[text] || text : text;
}

function labelText(element, text) {
  element.textContent = translate(text);
  delete element.dataset.studyLabel;
  if (Object.hasOwn(labelsEN, text)) element.dataset.studyLabel = text;
  return element;
}

function studyPage(page) {
  resetView();
  stopVoiceSession();
  $("#learning-points").hidden = true;
  document.body.dataset.studyPage = page;
  $("#composer").hidden = page !== "home";
  const hero = $(".hero");
  if (page === "home") hero.setAttribute("aria-labelledby", "main-title");
  else hero.removeAttribute("aria-labelledby");
  $("#exam-resume").hidden = true;
  $(".sidebar").hidden = page !== "history";
  if (page !== "lesson") $("#result").hidden = true;
  window.scrollTo({top: 0, behavior: "instant"});
}

let localeRendered;
function applyStudyLanguage() {
  document.documentElement.lang = studyLocale === "en" ? "en" : "zh-Hans";
  document.title = translate("学习助手");
  updateVoiceLanguage();
  $("#locale").textContent = studyLocale === "en" ? "中文" : "English";
  document.querySelectorAll("[data-study-label]").forEach(element => {
    if (element.childElementCount === 0) element.textContent = translate(element.dataset.studyLabel);
    else if (element.firstChild?.nodeType === Node.TEXT_NODE) {
      element.firstChild.nodeValue = translate(element.dataset.studyLabel);
    }
  });
  document.querySelectorAll("[data-study-aria]").forEach(element => {
    const label = translate(element.dataset.studyAria);
    const subject = element.dataset.ariaSubject || translate(element.dataset.ariaSubjectLabel || "");
    element.setAttribute("aria-label", subject ? label + " " + subject : label);
  });
  document.querySelectorAll("[data-study-placeholder]").forEach(element => {
    element.placeholder = translate(element.dataset.studyPlaceholder);
  });
  document.querySelectorAll("[data-content-language]").forEach(element => {
    element.hidden = element.dataset.contentLanguage !== studyLocale;
  });
  const inquiry = $("#result:not([hidden]) [data-inquiry-outline]");
  if (inquiry) renderInquiryPoints(inquiry);
  if (localeRendered && $("#result").contains(localeRendered.panel)) localeRendered.render();
}

function setupStudyUI() {
  document.querySelectorAll("header button, h1, h2, summary, summary span, button, .modes span, strong, .home-intro, label").forEach(element => {
    const text = element.firstChild?.nodeType === Node.TEXT_NODE ? element.firstChild.nodeValue.trim() : "";
    if (text && Object.hasOwn(labelsEN, text)) element.dataset.studyLabel = text;
  });
  document.querySelectorAll("[aria-label]").forEach(element => {
    const label = element.getAttribute("aria-label");
    if (Object.hasOwn(labelsEN, label)) element.dataset.studyAria = label;
  });
  document.querySelectorAll("[placeholder]").forEach(element => {
    element.dataset.studyPlaceholder = element.placeholder;
  });
  $("#locale").addEventListener("click", () => {
    studyLocale = studyLocale === "zh" ? "en" : "zh";
    deviceStorage.setItem("study-locale", studyLocale);
    applyStudyLanguage();
  });
  const settings = $("#settings-menu");
  const closeSettings = event => { if (settings.open && !settings.contains(event.target)) settings.open = false; };
  document.addEventListener("focusin", closeSettings);
  document.addEventListener("pointerdown", closeSettings);
  settings.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !settings.open) return;
    event.preventDefault();
    settings.open = false;
    settings.querySelector("summary").focus();
  });
  studyPage("home");
  applyStudyLanguage();
}

function inquiryTitle(question) {
  return question.trim().replace(/\s+/g," ").replace(/[?!？！。]+$/,"")
    .replace(/^(?:请问|我想(?:了解|学习)|what (?:is|are)\s+)/i,"")
    .replace(/(?:是什么|是什么意思|是做什么的)$/,"").trim().slice(0,56) || question.slice(0,56);
}

function shortInquiryTitle(question) {
  const topic = inquiryTitle(question).split(/[？?。；;、]/, 1)[0];
  const limit = /[\p{Script=Han}]/u.test(topic) ? 24 : 52;
  return topic.length > limit ? topic.slice(0, limit).trimEnd() + "…" : topic;
}

function markdownCells(row) {
  const cells = [""];
  let delimiter = 0, pipes = 0;
  row = row.trim();
  for (let i = 0; i < row.length; i++) {
    const character = row[i];
    if (character === "\\" && (row[i + 1] === "|" || row[i + 1] === "\\")) {
      cells[cells.length - 1] += row[++i];
    } else if (character === "\x60") {
      const length = row.slice(i).match(/^\x60+/)[0].length;
      if (length === delimiter) delimiter = 0;
      else if (!delimiter && [...row.slice(i + length).matchAll(/\x60+/g)].some(match => match[0].length === length)) {
        delimiter = length;
      }
      cells[cells.length - 1] += row.slice(i, i + length);
      i += length - 1;
    } else if (character === "|" && !delimiter) {
      pipes++;
      cells.push("");
    } else {
      cells[cells.length - 1] += character;
    }
  }
  if (!pipes) return null;
  if (!cells[0]) cells.shift();
  if (!cells.at(-1)) cells.pop();
  return cells.map(value => value.trim());
}

function compactNumberedSteps(line) {
  const start = line.match(/^\s*(\d{1,2})[）)]\s*\D/u);
  if (!start) return line;
  let next = Number(start[1]) + 1;
  return line.replace(/[ \t]+(\d{1,2})([）)])\s*(?=\D)/gu, (text, number, mark) => {
    if (Number(number) !== next) return text;
    next++;
    return "\n" + number + mark;
  });
}

function studyMarkdownBlocks(response) {
  const blocks = [];
  let lines = [], fence;
  for (const line of response.split(/\r?\n/)) {
    const marker = line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/);
    if (fence && marker && marker[1][0] === fence[0] && marker[1].length >= fence.length && !marker[2].trim()) {
      blocks.push({code: true, lines});
      lines = [];
      fence = undefined;
    } else if (!fence && marker) {
      blocks.push({code: false, lines});
      lines = [];
      fence = marker[1];
    } else lines.push(line);
  }
  blocks.push({code: Boolean(fence), lines});
  return blocks;
}

function inquiryText(response, className = "answer", blocks = studyMarkdownBlocks(response), {compactSteps = true} = {}) {
  const content = node("div", "", className);
  function inline(el, text) {
    const appendText = value => {
      for (const piece of value.split(/(\*\*[^*\n]+\*\*)/)) {
        if (piece.startsWith("**") && piece.endsWith("**")) {
          const bold = node("strong");
          bold.textContent = piece.slice(2,-2);
          el.append(bold);
        } else el.append(piece);
      }
    };
    const markers = [...text.matchAll(/\x60+/g)];
    const nextOfLength = new Map();
    const pairs = markers.map(() => -1);
    for (let i = markers.length - 1; i >= 0; i--) {
      const width = markers[i][0].length;
      pairs[i] = nextOfLength.get(width) ?? -1;
      nextOfLength.set(width, i);
    }
    let start = 0;
    for (let i = 0; i < markers.length; i++) {
      const end = pairs[i];
      if (end < 0) continue;
      const opener = markers[i], closer = markers[end];
      appendText(text.slice(start, opener.index));
      const code = node("code");
      let value = text.slice(opener.index + opener[0].length, closer.index);
      if (value.startsWith(" ") && value.endsWith(" ") && value.trim()) value = value.slice(1, -1);
      code.textContent = value;
      el.append(code);
      start = closer.index + closer[0].length;
      i = end;
    }
    appendText(text.slice(start));
  }
  for (const {code, lines} of blocks) {
    if (code) {
      const block = node("pre");
      block.append(node("code", lines.join("\n")));
      content.append(block);
      continue;
    }
    let lists = [];
    const text = lines.join("\n").replace(/([=×÷])[^\S\r\n]*\n[^\S\r\n]*(?![1-9]\d{0,2}(?:\.\s|[）)、]))(?=[\d(（])/gu, "$1 ");
    const rows = compactSteps ? text.split("\n").flatMap(line => compactNumberedSteps(line).split("\n")) : text.split("\n");
    for (let i = 0; i < rows.length; i += 1) {
      const raw = rows[i];
      const line = raw.trim();
      if (!line) { lists = []; continue; }
      if (line.includes("|") && rows[i + 1]?.includes("|")) {
        const headers = markdownCells(line), separator = markdownCells(rows[i + 1]);
        if (headers?.length && headers.length === separator?.length && separator.every(cell => /^:?-{3,}:?$/.test(cell))) {
          lists = [];
          const wrapper = node("div", "", "table-scroll"), table = node("table");
          const head = node("thead"), body = node("tbody");
          const row = values => {
            const tr = node("tr");
            values.forEach(value => { const td = node("td"); inline(td, value); tr.append(td); });
            return tr;
          };
          const header = node("tr");
          headers.forEach(value => { const th = node("th"); th.scope = "col"; inline(th, value); header.append(th); });
          head.append(header);
          i += 1;
          for (let values; rows[i + 1] && (values = markdownCells(rows[i + 1])); i++) {
            if (values.length === headers.length) body.append(row(values));
            else {
              const malformed = row([translate("列数不匹配") + " · " + rows[i + 1]]);
              malformed.firstElementChild.colSpan = headers.length;
              body.append(malformed);
            }
          }
          table.append(head, body);
          wrapper.append(table);
          content.append(wrapper);
          continue;
        }
      }
      const item = line.match(/^(?:(\d{1,3})(?:[）)、](?!\s*\d)|\.\s+)|([①-⑳])|([-*•])\s+)\s*(.+)$/u);
      if (item) {
        const tag = item[3] ? "ul" : "ol";
        const indent = raw.match(/^\s*/)[0].replace(/\t/g, "    ").length;
        while (lists.length && lists.at(-1).indent > indent) lists.pop();
        if (lists.at(-1)?.indent === indent && lists.at(-1).list.localName !== tag) lists.pop();
        if (lists.at(-1)?.indent !== indent) {
          const list = node(tag);
          if (tag === "ol") list.start = item[1] ? Number(item[1]) : item[2].codePointAt(0) - 0x2460 + 1;
          (lists.at(-1)?.list.lastElementChild || content).append(list);
          lists.push({indent, list});
        }
        const li = node("li");
        if (tag === "ol") li.value = item[1] ? Number(item[1]) : item[2].codePointAt(0) - 0x2460 + 1;
        inline(li,item[4]); lists.at(-1).list.append(li);
        continue;
      }
      lists = [];
      const mark = className === "grading" && line.match(/^([✓✔?？✗✘])\s*(.+)$/u);
      const el = node(/^#{1,6}\s/.test(line) ? "h3" : "p");
      if (mark) el.className = /[✓✔]/.test(mark[1]) ? "grade-good" : /[?？]/.test(mark[1]) ? "grade-check" : "grade-fix";
      inline(el,line.replace(/^#{1,6}\s+/, ""));
      content.append(el);
    }
  }
  return content;
}

function renderInquiryPoints(answerBlock) {
  const visibleAnswer = answerBlock.querySelector("[data-content-language]:not([hidden])") || answerBlock;
  const headings = [...visibleAnswer.querySelectorAll("h3")].filter(heading =>
    /[\p{L}]{2}/u.test(heading.textContent) && !/^\s*[=+−\d]/.test(heading.textContent));
  const rail = $("#learning-points");
  rail.hidden = !headings.length;
  rail.replaceChildren();
  if (!headings.length) return;
  const list = node("ul");
  headings.forEach((heading, index) => {
    heading.id = "inquiry-section-" + (visibleAnswer.dataset.contentLanguage || "single") + "-" + index;
    const link = node("a", heading.textContent);
    link.href = "#" + heading.id;
    const item = node("li");
    item.append(link);
    list.append(item);
  });
  rail.append(node("h2", "知识点"), list);
}

function inquiryLanguages(response) {
  const blocks = studyMarkdownBlocks(response);
  const line = blocks.findIndex(block => !block.code && block.lines.some(text => text.trim() === "<<EN>>"));
  const separator = line >= 0 ? blocks[line].lines.findIndex(text => text.trim() === "<<EN>>") : -1;
  if (separator < 0) return inquiryText(response);
  const parts = [
    [...blocks.slice(0, line), {lines: blocks[line].lines.slice(0, separator)}],
    [{lines: blocks[line].lines.slice(separator + 1)}, ...blocks.slice(line + 1)]
  ];
  if (parts.some(part => !part.some(block => block.lines.some(text => text.trim())))) return inquiryText(response);
  const container = node("div");
  for (const [index, language] of ["zh", "en"].entries()) {
    const localized = parts[index].map(block => block.code ? block :
      {...block, lines: block.lines.filter(line => line.trim() !== "<<EN>>")});
    const block = inquiryText("", "answer", localized);
    block.dataset.contentLanguage = language;
    block.lang = language === "en" ? "en" : "zh-Hans";
    block.hidden = studyLocale !== language;
    container.append(block);
  }
  return container;
}

function inquiryPractice(practice, draft) {
  const panel = section("先答一道题");
  panel.classList.add("practice-block");
  panel.append(node("p", "随堂自查，不计入掌握度。", "line-note"));
  panel.append(inquiryLanguages(practice.prompt_zh + "\n<<EN>>\n" + practice.prompt_en));
  const field = input("你的答案", panel, control => { control.rows = 2; control.value = draft?.answer || ""; }, "textarea");
  const solution = node("div", "", "practice-solution");
  solution.id = "inquiry-practice-explanation";
  solution.tabIndex = -1;
  solution.hidden = !draft?.revealed;
  solution.append(node("h3", "参考解析"), inquiryLanguages(practice.solution_zh + "\n<<EN>>\n" + practice.solution_en));
  const reveal = () => {
    solution.hidden = false;
    for (const control of buttons) control.setAttribute("aria-expanded", "true");
    solution.focus({preventScroll: true});
    solution.scrollIntoView({block: "nearest", behavior: "instant"});
  };
  const buttons = [button("查看参考解析", () => {
    if (!field.value.trim()) { field.focus(); throw new Error(translate("请先填写答案")); }
    reveal();
  }, true), button("直接看解析", reveal)];
  for (const control of buttons) {
    control.setAttribute("aria-controls", solution.id);
    control.setAttribute("aria-expanded", String(!solution.hidden));
  }
  actions(panel, ...buttons);
  panel.append(solution);
  panel.readDraft = () => ({answer: field.value, revealed: !solution.hidden});
  return panel;
}

async function openInquiry(id, title) {
  const data = await api("network/open", {id});
  const generation = data.note.generation || {};
  if (generation.quiz_only) return openQuiz(id, title || inquiryTitle(data.note.question), undefined, () => showHome());
  const mode = generation.mode === "explore" ? "explore" : "answer";
  drawInquiry(data.note.question || title, data.localized_answer || data.note.answer, id, generation.followups || [],
    {mode, parent_id: data.note.parent_id}, {...generation, archived_parent: Boolean(data.note.archived)});
  focusLearningResult();
}

async function openLessonQuiz(sid, nodeCode, title) {
  const prepared = await api("quiz/lesson", {session_id: sid, node_code: nodeCode});
  await recent();
  await openQuiz(prepared.id, title, prepared, () => openCourse(sid));
}

async function openQuiz(id, title, initial, back, {omitExplanation = false, count = 3, scenario, materials = []} = {}) {
  let data = initial || await api("quiz/state", {id});
  if (!data.items.length) data = await api("quiz/prepare", {id, ...(count === 1 && {count}), ...(scenario && {scenario}),
    material_refs: materials.filter(item => item.reference).map(item => item.reference),
    materials: materialPayload(materials.filter(item => !item.reference)),
    ...(omitExplanation && {omit_explanation: true})});
  if (state.sessionKey) tabStorage.setItem(state.sessionKey + ":quiz", id);
  rememberActivity({type: "quiz", id, title});
  let retest = Boolean(data.retest);
  const activeItems = () => retest ? data.retest.items : data.items;
  function position() {
    const items = activeItems();
    const next = items.findIndex(item => !item.retired && item.selected == null);
    return next < 0 ? items.length : next;
  }
  let index = position();
  const conflictingChoices = new Map();
  show(title);
  const panel = node("div", "", "quiz-page");
  result.append(panel);
  let variantFields = [];
  let variantExcerpts = [];
  function render(focus = false) {
    if (variantFields.length) variantExcerpts = variantFields.map(field => field.value);
    variantFields = [];
    panel.replaceChildren();
    const items = activeItems();
    const variant = retest && data.retest.kind === "variant";
    for (const ref of data.material_versions || []) panel.append(node("p", translate("使用的资料版本") + " · " + (ref.title || ref.id) + " v" + ref.revision, "line-note"));
    panel.append(node("p", variant ? "本次复测 · 新情境" : retest ? "本次复测 · 重复练习" : "首次作答", "line-note"));
    if (retest) panel.append(node("p", variant ? "变式用于练习，暂不计入独立掌握度。" : "原题复习，不计入独立掌握度。", "line-note"));
    if (index >= items.length) {
      const graded = items.filter(item => !item.retired);
      const right = graded.filter(item => item.selected === item.correct).length;
      panel.append(node("h3", "复习完成"), node("p", right + " / " + graded.length));
      if (items.some(item => item.retired)) panel.append(node("p", "旧题已纠正，原作答保留，该题不计分。", "line-note"));
      actions(panel, button(!retest && data.retest && data.retest.items.some(item => item.selected == null)
        ? "继续复测" : variant ? "重做这组变式" : "再测一次", async () => {
        data = await api("quiz/retest", {id, ...(variant && {variant_round_id: data.retest.id})});
        retest = true;
        index = position();
        render(true);
      }, true),
        button("重新查看解析", () => { index = 0; render(true); }));
      if (data.variant_available === false) panel.append(node("p", translate("请选择原资料重新创建自测。"), "line-note"));
      else if (!data.retest?.items.some(item => !item.retired && item.selected == null)) {
        const refs = (data.material_versions || []).map(({id, revision}) => ({id, revision}));
        const fields = variantFields;
        if (data.variant_needs_sources) {
          const sources = section("原自测资料");
          const addExcerpt = (value = "") => {
            if (refs.length + fields.length < 4) fields.push(input("原始摘录", sources, field => {
              field.maxLength = 3000;
              field.value = value;
            }, "textarea"));
          };
          if (variantExcerpts.length) variantExcerpts.forEach(addExcerpt);
          else if (!refs.length) addExcerpt();
          if (refs.length < 4) actions(sources, button("添加原始摘录", () => addExcerpt()));
          panel.append(sources);
        }
        actions(panel, button("生成变式题", async () => {
          const materials = fields.map(field => field.value.trim()).filter(Boolean);
          data = await api("quiz/variant", {id, ...(refs.length && {material_refs: refs}), ...(materials.length && {materials})});
          variantFields = [];
          variantExcerpts = [];
          retest = true;
          index = position();
          render(true);
        }));
      }
    } else {
      const item = items[index];
      const {selected} = item;
      const conflict = conflictingChoices.get((retest ? data.retest.id : "first") + ":" + index);
      panel.append(node("p", (index + 1) + " / " + items.length, "line-note"), inquiryText(item[studyLocale], "exercise-prompt"));
      const list = node("div", "", "quiz-options");
      item["options_" + studyLocale].forEach((option, choice) => {
        const optionButton = button(option, async () => {
          list.querySelectorAll("button").forEach(control => { control.disabled = true; });
          const requestedRound = retest ? data.retest.id : null;
          const requestedIndex = index;
          try {
            data = await api("quiz/submit", {id, index: requestedIndex, option: choice,
              ...(requestedRound && {retest_id: requestedRound})});
          } catch (error) {
            if (error.code !== "E_CONFLICT") throw error;
            const current = await api("quiz/state", {id});
            if (requestedRound && current.retest?.id !== requestedRound) throw error;
            const item = (requestedRound ? current.retest.items : current.items)[requestedIndex];
            if (item?.retired) data = current;
            else {
              const saved = item?.selected;
              if (saved == null || saved === choice) throw error;
              data = current;
              conflictingChoices.set((requestedRound || "first") + ":" + requestedIndex, choice);
            }
          } finally {
            if (panel.isConnected) render(true);
          }
        });
        optionButton.disabled = selected != null || Boolean(item.retired);
        if (selected != null) {
          const states = [];
          if (item.correct === choice) {
            optionButton.classList.add("correct-option");
            states.push(translate("正确选项"));
          }
          if (selected === choice) {
            optionButton.classList.add("selected-option");
            states.push(translate(conflict == null ? "你的选择" : "服务器已记录的选项"));
          }
          if (states.length) optionButton.append(node("span", " · " + states.join(" · ")));
        }
        list.append(optionButton);
      });
      panel.append(list);
      if (conflict != null) {
        const warning = node("p", translate("其他页面已提交。你的这次选择未记录") + " · " +
          item["options_" + studyLocale][conflict], "line-note");
        warning.setAttribute("role", "status");
        panel.append(warning);
      }
      if (selected != null || item.retired) {
        const label = item.retired ? "旧题已纠正，原作答保留，该题不计分。" :
          selected === item.correct ? "正确" : "这题还没答对";
        panel.append(node("h3", label));
        if (item.retired) {
          if (item.correction) panel.append(node("p", translate("勘误说明") + " · " + item.correction, "line-note"));
        } else panel.append(inquiryText(item["explanation_" + studyLocale], "lesson-copy"));
        if (item.retired && selected != null) panel.append(node("p", translate("原作答") + " · " + item["options_" + studyLocale][selected]));
        actions(panel, button(index === items.length - 1 ? "查看结果" : "下一题",
          () => { index += 1; render(true); }, true));
      }
      if (index > 0) actions(panel, button("上一步", () => { index -= 1; render(true); }));
    }
    if (retest) actions(panel, button("查看首次作答", () => {
      retest = false;
      index = 0;
      render();
    }));
    if (data.retest_history?.length) {
      const records = node("details", "", "secondary-tools");
      const list = node("ul", "", "plain-list");
      records.append(node("summary", "复测记录"), list);
      function addRound(old) {
        const label = retestDate(old.created_at);
        const kind = translate(old.kind === "variant" ? "变式复测" : "原题复测");
        const row = node("li");
        const score = old.answered < old.total ? translate("进行中") + " · " +
          translate("已作答 {done} 道，共 {total} 道").replace("{done}", old.answered).replace("{total}", old.total) :
          old.correct + " / " + old.total;
        row.append(button(label + " · " + kind + " · " + score,
          () => openRetestHistory(id, old.id, title, () => openQuiz(id, title, data, back))));
        list.append(row);
      }
      data.retest_history.forEach(addRound);
      if (data.retest_next) actions(records, button("查看更早复测", async () => {
        const page = await api("quiz/rounds", {id, before_id: data.retest_next});
        data.retest_history = [...data.retest_history, ...page.retest_history];
        data.retest_next = page.retest_next;
        render();
        panel.querySelector("details").open = true;
      }));
      panel.append(records);
    }
    actions(panel, button(back ? "返回记录" : "返回首页", () => {
      if (state.sessionKey) tabStorage.removeItem(state.sessionKey + ":quiz");
      return back ? back() : showHome();
    }));
    if (focus) {
      const target = panel.querySelector("h3, .exercise-prompt");
      const feedback = panel.querySelector("h3");
      if (feedback || target) {
        (feedback || target).tabIndex = -1;
        (feedback || target).focus();
      }
    }
  }
  localeRendered = {panel, render};
  render();
  focusLearningResult();
}

function retestDate(value) {
  if (!value) return translate("较早记录，时间未知");
  return formatAccountTime(value);
}

async function openRetestHistory(id, retestId, title, back) {
  const data = await api("quiz/history", {id, retest_id: retestId});
  const pending = data.items.some(item => !item.retired && item.selected == null);
  show(title);
  const panel = node("div");
  result.append(panel);
  const render = () => {
    panel.replaceChildren(node("h3", data.kind === "variant" ? "变式复测" : "原题复测"),
      node("p", retestDate(data.created_at), "line-note"));
    for (const item of data.items) {
      const row = node("section");
      row.append(inquiryText(item[studyLocale]));
      if (item.selected != null) row.append(node("p", translate("原作答") + " · " + item["options_" + studyLocale][item.selected]));
      if (item.retired) {
        row.append(node("p", "旧题已纠正，原作答保留，该题不计分。"));
        if (item.correction) row.append(node("p", translate("勘误说明") + " · " + item.correction, "line-note"));
      } else if (item.selected != null) {
        row.append(node("p", item.selected === item.correct ? "✓ " + translate("正确") :
          "✗ " + translate("正确答案") + " · " + item["options_" + studyLocale][item.correct]),
        inquiryText(item["explanation_" + studyLocale] || ""));
      } else row.append(node("p", "未答"));
      panel.append(row);
    }
  };
  localeRendered = {panel, render};
  render();
  if (pending) actions(result, button("继续这轮复测", async () => {
    const current = await api("quiz/state", {id});
    if (current.retest?.id !== retestId) throw new Error(translate("请重新打开最新的复测。"));
    await openQuiz(id, title, current, back);
  }, true));
  actions(result, button("返回记录", back));
  focusLearningResult();
}

function videoSearch() {
  const section = node("section");
  section.append(node("h3", "按当前主题查找视频"),
    node("p", "输入准备发送给视频平台的关键词。请勿包含姓名、编号或私有资料。", "line-note"));
  const field = input("视频搜索关键词", section, control => { control.maxLength = 100; });
  const preview = node("p", "", "line-note");
  const links = node("div", "", "button-row");
  section.append(preview, links);
  for (const [text, url] of [["打开 YouTube 搜索", "https://www.youtube.com/results?search_query="],
                             ["打开 Bilibili 搜索", "https://search.bilibili.com/all?keyword="]]) {
    const link = node("a", text, "video-source");
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.dataset.provider = url;
    links.append(link);
  }
  const update = () => {
    const query = field.value.trim();
    preview.textContent = query ? translate("即将发送") + " · " + query : "";
    links.hidden = !query;
    for (const link of links.children) {
      if (query) link.href = link.dataset.provider + encodeURIComponent(query);
      else link.removeAttribute("href");
    }
  };
  field.addEventListener("input", update);
  update();
  return section;
}

function relatedVideos(back) {
  show("相关视频");
  result.append(videoSearch());
  actions(result, button("返回讲解", back));
  focusLearningResult();
}
