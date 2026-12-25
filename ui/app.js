"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const h = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const ROUTES = {home:"首页 · 今日",path:"学习路径",plan:"学习计划",journal:"学习日志",quiz:"测验中心",report:"月度报告",settings:"目标与时间",account:"账户与数据",replan:"调整预览"};
const LEGACY_ROUTES = {today:"home",calendar:"plan",onboarding:"settings",availability:"settings"};
const LABELS = {unassessed:"未评估",learning:"学习中",mastered:"已掌握",weakened:"复测变弱"};
const REVIEW_LABELS = {unscheduled:"未安排",scheduled:"已安排",due:"到期复习"};
const MEASUREMENT_LABELS = {immediate:"即时表现",delayed:"延迟保持",practice:"练习表现"};
const CONFIDENCE_LABELS = {low:"较低",medium:"一般",high:"较高"};
const TASK_LABELS = {planned:"待开始",pending:"待开始",started:"进行中",in_progress:"进行中",skipped:"待重排",completed:"已完成",done:"已完成",overdue:"已逾期",pending_replan:"待重排",replanned:"已重排",cancelled:"已取消"};
const TYPES = {study:"学习", stage:"阶段验收", journal:"写日志", learn:"学习",review:"复习",quiz:"测验",practice:"练习",relearn:"重学"};
const DAYS = ["一","二","三","四","五","六","日"];
const MODES = {
  daily:["每日混合","检查近日学习或复习内容。"],
  stage:["阶段验收","按阶段范围检查知识点覆盖与达标条件。"],
  self:["自由自测","自主选择知识点练习，查看答题结果和证据。"]
};
const standalone = location.protocol === "file:";
const controller = {
  state:null, session:null, route:"home", date:null, calendar:"month", pending:false, preview:null, reportTopic:null,
  journal:null, quizMode:"daily", quizTopic:"", quizTask:null, quizReview:false, quizPractice:null, attempt:null, result:null, exports:new Map(), selectedNode:null
};
let sessionChanges;
let reloadingSession = false;
const compactRail = window.matchMedia("(max-width: 899px)");
const eligibilityFor = id => controller.state.quiz_eligibility?.[id];
let eligibilityTimer;
let clockOffset = 0;

const dateObject = value => new Date(value + "T12:00:00Z");
const iso = date => date.toISOString().slice(0,10);
function moveDate(value, days) {
  const date = dateObject(value);
  date.setUTCDate(date.getUTCDate() + days);
  return iso(date);
}
function moveMonth(value, months) {
  const date = dateObject(value);
  date.setUTCDate(1);
  date.setUTCMonth(date.getUTCMonth() + months);
  return iso(date);
}
function formatDate(value, options = {month:"long",day:"numeric"}) {
  const date = dateObject(value);
  return Number.isNaN(+date) ? "—" : new Intl.DateTimeFormat("zh-CN", {...options,timeZone:"UTC"}).format(date);
}
function formatTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Shanghai"}).format(new Date(value));
}
const weekDay = value => dateObject(value).getUTCDay() || 7;
const asMinutes = value => value.split(":").reduce((n, v) => n * 60 + Number(v), 0);
const duration = task => asMinutes(task.end) - asMinutes(task.start);
const taskTopic = task => task.topic_id || task.knowledge_id;
const topic = id => controller.state.topics.find(t => t.id === id);
const topicName = id => topic(id)?.name || id;
const tag = (name, variant = "") => `<span class="tag ${variant}">${h(name)}</span>`;
const badge = (key, label = null) => `<span class="status-dot"><i class="dot ${Object.hasOwn(LABELS,key) ? key : "unassessed"}" aria-hidden="true"></i>${h(typeof label === "string" ? label : LABELS[key] || LABELS.unassessed)}</span>`;
const masteryState = node => node.mastery_state || node.core_state || (node.state === "due" ? "mastered" : node.state);
function reviewInfo(node) {
  if (node.review) return node.review;
  const state = node.state === "due" ? "due" : node.next_review_at ? "scheduled" : "unscheduled";
  return {state,next_review_at:node.next_review_at};
}
function reviewBadge(state,topicId) {
  return `<span class="status-dot"><i class="review-dot review-${Object.hasOwn(REVIEW_LABELS,state) ? state : "unscheduled"}" aria-hidden="true"></i>${h(typeof topicId === "string" && eligibilityFor(topicId)?.action === "wait" ? "等待间隔" : REVIEW_LABELS[state] || REVIEW_LABELS.unscheduled)}</span>`;
}
function materialsOnly(id) {
  const covered = controller.state?.quiz_topics;
  return Array.isArray(covered) && !covered.includes(id);
}
function coverageNote(id) {
  const missing = topic(id)?.prerequisites.filter(materialsOnly) || [];
  return [materialsOnly(id) ? "仅有学习材料。浏览或完成学习不会产生测验分数。" : "",
    missing.length ? "前置 " + missing.map(key => key + " " + topicName(key)).join("、") + " 暂无测验，当前无法自动解锁。仍可查看下方资源。" : ""].join("");
}
const masteryLabel = node => materialsOnly(node.id) && node.score == null ? "仅有材料" : node.evidence_kind === "fixed" && masteryState(node) === "mastered" ?
  "基础达标（同题）" : LABELS[masteryState(node)];
const nodeBadge = node => badge(masteryState(node),masteryLabel(node));
const topicBadges = node => `<span class="topic-badges">${nodeBadge(node)}${reviewBadge(reviewInfo(node).state,node.id)}</span>`;
const link = (target, text, css = "") => `<a class="btn stack-link ${css}" href="#${target}">${h(text)}</a>`;
const action = (id, text, opts = {}) => `<button type="button" class="btn ${opts.css || ""}" data-action="${id}"${opts.value == null ? "" : ` data-value="${h(opts.value)}"`}${opts.write && standalone ? " disabled" : ""}>${h(text)}</button>`;
const empty = text => `<p class="empty">${h(text)}</p>`;
const panel = (title, body, note = "") => `<section class="panel"><header class="panel-head"><h2 class="panel-title">${h(title)}</h2>${note ? `<span class="panel-note">${h(note)}</span>` : ""}</header>${body}</section>`;
const body = html => `<div class="panel-body">${html}</div>`;
const heading = (title, desc, actions = "", eyebrow = "") => `<header class="page-head page-head-row"><div>${eyebrow ? `<p class="page-eyebrow">${h(eyebrow)}</p>` : ""}<h1 class="page-title">${h(title)}</h1><p class="page-desc">${h(desc)}</p></div>${actions ? `<div class="acts">${actions}</div>` : ""}</header><p class="feedback page-feedback" id="message" role="status"></p>`;

function setMessage(message, error = false) {
  const signingIn = !$("#signIn").hidden;
  const surface = $(signingIn ? "#signInMessage" : "#message");
  if (!surface) return;
  surface.textContent = message;
  surface.classList.toggle("error", error);
  if (signingIn) return;
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("on");
  clearTimeout(setMessage.timer);
  setMessage.timer = setTimeout(() => toast.classList.remove("on"), 3400);
}
// Only journal, report and account need complete page data. All topic timelines are paged.
const needsDetails = route => ["journal","report","account"].includes(route);
const statePath = route => needsDetails(route) ? "/state?view=screen" : "/state?view=home";
async function api(path, method = "GET", data) {
  const response = await fetch("/api" + path, {
    method,
    ...(data === undefined ? {} : {headers:{"Content-Type":"application/json"},body:JSON.stringify(data)})
  });
  const value = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    const code = value?.error?.code;
    if (code === "sign_in_required" && controller.state) restartSession();
    throw Object.assign(new Error(value?.error?.message || `请求失败（${response.status}）`),{status:response.status,code});
  }
  const owner = value?.state?.account || value?.account;
  if (owner && controller.session?.required && owner.status !== "deleted" &&
      owner.name !== controller.session.username) {
    restartSession();
    throw new Error("会话已变更，请重新登录。");
  }
  return value;
}
function restartSession(announce = false) {
  if (reloadingSession) return;
  reloadingSession = true;
  clearQuizStorage();
  if (announce) sessionChanges?.postMessage("session-changed");
  const dialog = $("#dialog");
  if (dialog.open) dialog.close("cancel");
  closeNode();
  openRail(false);
  $("#toast").classList.remove("on");
  $("#shell").hidden = true;
  $("#signIn").hidden = true;
  $("#sessionLoading").hidden = false;
  $("#sessionGate").hidden = false;
  location.reload();
}
function showSignIn() {
  clearQuizStorage();
  $("#sessionLoading").hidden = true;
  $("#signIn").hidden = false;
  $("#signInUsername").focus();
}
function receiveState(state) {
  if (state.account.status === "deleted") {
    clearQuizStorage();
    resetQuiz();
    closeNode();
  }
  const serverNow = Date.parse(state.server_now || state.report?.learning?.cutoff_at);
  if (Number.isFinite(serverNow)) clockOffset = serverNow - Date.now();
  controller.state = state;
  if (Array.isArray(state.exports)) syncExports(state.exports);
}
function openApp(state) {
  if (!standalone && state.account.status !== "deleted") {
    const owner = [controller.session?.username || "",state.profile_mode || ""].join("/");
    if (quizStorage("owner") !== owner) clearQuizStorage();
    quizStorage("owner",owner);
  }
  receiveState(state);
  controller.date = state.today;
  const session = controller.session;
  $("#topSession").hidden = !session?.required;
  $("#sessionUsername").textContent = session?.username || "";
  $("#sessionGate").hidden = true;
  $("#shell").hidden = false;
  navigate();
}
async function loadSession() {
  try {
    const session = await api("/session");
    controller.session = session;
    if (session.required) {
      if ("BroadcastChannel" in window) {
        sessionChanges = new BroadcastChannel("skillpath-session");
        sessionChanges.onmessage = () => restartSession();
      }
      if (!session.authenticated) {
        showSignIn();
        return;
      }
    }
    const hash = location.hash.slice(1);
    const state = await api(statePath(LEGACY_ROUTES[hash] || hash));
    openApp(state);
    if (state.account.status !== "deleted") await restoreQuizOnLoad();
  } catch (error) {
    if (error.code === "sign_in_required") {
      showSignIn();
      return;
    }
    $("#sessionLoading").textContent = "暂时无法连接 SkillPath。请检查服务后刷新页面。";
  }
}
async function perform(trigger, operation) {
  if (standalone || controller.pending || reloadingSession) return;
  controller.pending = true;
  const focused = document.activeElement === trigger;
  trigger.disabled = true;
  try {
    await operation();
  } catch (error) {
    if (error.code !== "account_deleted" || !await showDeletedAccount()) {
      setMessage(error.message || "连接失败，请重试。", true);
    }
  } finally {
    trigger.disabled = false;
    controller.pending = false;
    if (focused && trigger.isConnected && document.activeElement === document.body) trigger.focus();
  }
}
function update(state, message) {
  if (controller.state?.account.status === "deleted" && state.account.status !== "deleted") return;
  receiveState(state);
  controller.preview = null;
  render();
  if (message) setMessage(message);
}
async function write(path, method, data, message, savedForm) {
  const state = await api(path.startsWith("/tasks/") ? path + "?view=home" : path, method, data);
  // Saving one settings panel must not discard edits made in the other two.
  const drafts = $$('[data-form="goal"],[data-form="weekly"],[data-form="exception"]')
    .filter(form => form.dataset.dirty && form.dataset.form !== savedForm)
    .map(form => [form.dataset.form,new FormData(form)]);
  update(state, message);
  for (const [name,values] of drafts) {
    const form = $(`[data-form="${name}"]`);
    if (!form) continue;
    for (const field of form.elements) {
      if (field.type === "checkbox") field.checked = values.getAll(field.name).includes(field.value);
      else if (field.name && values.has(field.name)) field.value = values.get(field.name);
    }
    form.dataset.dirty = "true";
  }
}
function openRail(isOpen) {
  $("#sidebar").inert = compactRail.matches && !isOpen;
  $("#sidebar").classList.toggle("open", isOpen);
  $("#scrim").classList.toggle("on", isOpen);
  $("#burger").setAttribute("aria-expanded", String(isOpen));
  if (isOpen) $(".nav-item.active")?.focus();
}
function closeNode(restore = false) {
  const drawer = $("#drawer");
  if (drawer.hidden) return;
  drawer.classList.remove("open");
  drawer.hidden = true;
  controller.nodeHistory = null;
  if (restore) controller.nodeTrigger?.focus();
}
function go(route) {
  if (location.hash !== "#" + route) location.hash = route;
  else navigate();
}
async function navigate() {
  const hash = location.hash.slice(1);
  const canonical = LEGACY_ROUTES[hash] || hash;
  const route = Object.hasOwn(ROUTES,canonical) ? canonical : "home";
  if (!controller.state) return;
  while (controller.state.view === "home" && needsDetails(route) &&
         controller.state.account.status !== "deleted") {
    const before = controller.state;
    try {
      const next = await api(statePath(route));
      if (location.hash.slice(1) !== hash || reloadingSession) return;
      if (controller.state === before) receiveState(next);
    } catch (error) {
      if (location.hash.slice(1) === hash && !reloadingSession) {
        history.replaceState(null,"","#" + controller.route);
        setMessage(error.message || "暂时无法读取详情，请重试。",true);
      }
      return;
    }
  }
  controller.route = controller.state.account.status === "deleted" ? "account" : route;
  openRail(false);
  closeNode();
  render();
  $("#view").focus({preventScroll:true});
  window.scrollTo(0,0);
}
function render() {
  const state = controller.state;
  const active = state.account.status === "deleted" ? "account" : controller.route;
  if (state.view === "home" && needsDetails(active) && state.account.status !== "deleted") {
    // A write may finish after navigation. Never draw a report from an abbreviated response.
    void navigate();
    return;
  }
  const railPage = active === "replan" ? "plan" : active;
  $(".u-name").textContent = controller.session?.username || (state.profile_mode === "demo" ? "演示学习者" : state.account.name || "学习者");
  $(".u-goal").textContent = state.goal?.stage || "SkillPath";
  if (state.profile_mode) $(".top-hint").textContent = "第 33 小组 · " + (state.profile_mode === "learner" ? "学习档案" : "演示档案");
  $("#crumb").textContent = ROUTES[active];
  $$(".nav-item").forEach(item => {
    const chosen = item.dataset.route === railPage;
    item.classList.toggle("active",chosen);
    if (chosen) item.setAttribute("aria-current","page");
    else item.removeAttribute("aria-current");
  });
  const notice = standalone ? `<p class="notice">本地界面预览。启动 <code>py -3 design/demo_server.py</code> 后可保存、测验和导出数据。</p>` : "";
  $("#view").innerHTML = notice + VIEWS[active]();
  if (active === "path") mountGraph();
  if (active === "report") bindLearningTrend();
  if (active === "quiz") bindQuizForm();
  if (active === "replan") bindPreviewRange();
  if (active === "settings") $$("form[data-form]",$("#view")).forEach(form => {
    form.oninput = () => { form.dataset.dirty = "true"; };
  });
  scheduleEligibilityRefresh();
  bindAccountDeadline(active);
}
function nameTags(ids) {
  return (ids || []).map(id => tag(topicName(id),"pine")).join(" ");
}
function blankReason() {
  const explanation = controller.state.plan.explanation;
  return typeof explanation === "string" ? explanation : explanation?.summary || "暂无计划调整记录。";
}
function slotsOn(date) {
  const {weekly,exceptions} = controller.state.availability;
  return Object.hasOwn(exceptions,date) ? exceptions[date] : (weekly[weekDay(date)] || []);
}
function tasksFor(date) {
  return controller.state.tasks.filter(task => task.date === date).sort((a,b) => a.start.localeCompare(b.start));
}
function quizGateNote(gate) {
  if (!gate) return "";
  const when = gate.earliest_at ? "最早 " + beijingTime(gate.earliest_at) : "请按计划复习";
  const reasons = {
    study:"请先完成今天的同主题学习。",
    immediate:"可以开始正式即时测验。",
    wait:`尚未到正式复测时间。${when}。`,
    review:"可以开始正式换题复测。",
    resume:`原卷待续答，截止 ${beijingTime(gate.expires_at)}。`,
    exhausted:"本档案可用的新题组已用尽，可核对原作答或继续练习。",
    blocked:"暂不可进行正式测验，请查看计划和前置要求。"
  };
  const detail = /[\u4e00-\u9fff]/.test(gate.reason) ? gate.reason : QUIZ_REASON_LABELS[gate.reason];
  if (detail && gate.action === "wait") return `${detail}${when}。`;
  if (detail && gate.action === "resume") return `${detail}截止 ${beijingTime(gate.expires_at)}。`;
  if (gate.kind === "fixed" && detail) return detail;
  return (["blocked","study"].includes(gate.action) && detail) || reasons[gate.action] || detail || "";
}
function taskQuizAvailable(task) {
  if (task.date !== controller.state.today || !["planned","pending","started","in_progress","overdue"].includes(task.status)
      || !["quiz","stage","review"].includes(task.type) || !controller.state.quiz_topics.includes(taskTopic(task))) return false;
  const gate = eligibilityFor(taskTopic(task));
  if (!gate) return !task.formal_required && !waitingForStudy(task);
  if (gate.task_id && gate.task_id !== task.id) return false;
  if (gate.action === "resume") return Boolean(gate.quiz_id && gate.task_id === task.id);
  return gate.action === (task.type === "review" ? "review" : "immediate");
}
function waitingForStudy(task) {
  return task.pair_id && ["quiz","stage"].includes(task.type) && ["planned","pending","started","in_progress","overdue"].includes(task.status) &&
    !controller.state.tasks.some(t => t.id === task.pair_id && ["completed","done"].includes(t.status));
}
function unlinkedPractice(id) {
  return Boolean(eligibilityFor(id)) || tasksFor(controller.state.today).some(task => taskTopic(task) === id && waitingForStudy(task));
}
function admissionNote() {
  const {admission,profile_mode} = controller.state;
  if (!admission) return profile_mode === "demo" ? "演示档案含样例，月度学习表现只统计实际作答。" : "";
  const label = admission.source === "operator_confirmed" ? "已确认先修条件" : "演示准入";
  return `${admission.topics.join("、")} · ${admission.active ? label : "准入已失效"} · ${formatTime(admission.expires_at)} 到期。准入不计为掌握。`;
}
function nextQuizAction(id,css = "sm") {
  const gate = eligibilityFor(id);
  if (!gate) return "";
  const options = {value:id,css,write:true};
  if (gate.action === "resume") return action("resume-quiz","继续作答",{...options,value:gate.quiz_id});
  if (gate.action === "review") return action("due-quiz",gate.kind === "fixed" ? "开始同题复习" : "开始到期复测",options);
  if (gate.action === "immediate" && gate.task_id) return action("task-quiz","开始测验",{...options,value:gate.task_id});
  return "";
}
function homeQuizAction(tasks) {
  const available = tasks.filter(taskQuizAvailable);
  if (available.length > 1) return action("choose-task","选择今日测验",{css:"primary"});
  if (available.length === 1) {
    const task = available[0];
    const resume = eligibilityFor(taskTopic(task))?.action === "resume";
    return action("task-quiz",resume ? "继续作答" : "开始今日测验",{value:task.id,css:"primary"});
  }
  const ready = Object.entries(controller.state.quiz_eligibility || {}).filter(([,gate]) => ["resume","review"].includes(gate.action));
  if (ready.length === 1) return nextQuizAction(ready[0][0],"primary");
  return link("quiz","进入测验中心","primary");
}
function taskActions(task) {
  const done = ["completed","done","cancelled","replanned","skipped"].includes(task.status);
  const gate = eligibilityFor(taskTopic(task));
  if (done) {
    const restudy = gate?.action === "study" && gate.task_id === task.id && task.status === "completed";
    return action("node","查看知识点",{value:taskTopic(task),css:"sm"}) +
      (restudy ? action("task-restudy","重新学习并确认",{value:task.id,css:"sm primary",write:true}) : "");
  }
  const started = ["in_progress","started"].includes(task.core_status || task.status);
  const mayStart = task.date === controller.state.today && ["planned","pending","overdue"].includes(task.status);
  const localClock = new Intl.DateTimeFormat("en-GB",{hour:"2-digit",minute:"2-digit",hourCycle:"h23",timeZone:"Asia/Shanghai"}).format(new Date(Date.now()+clockOffset));
  const future = task.date > controller.state.today || (task.date === controller.state.today && task.start > localClock);
  const mayLock = future && ["planned","pending"].includes(task.status);
  const quiz = ["quiz","stage"].includes(task.type);
  const testedReview = task.type === "review" && (task.formal_required || gate?.task_id === task.id);
  const quizLabel = gate?.action === "resume" ? "继续作答" : quiz ? "开始测验" : "复测";
  return action("node","要点",{value:taskTopic(task),css:"sm"}) +
    (taskQuizAvailable(task) ? action("task-quiz",quizLabel,{value:task.id,css:"sm primary"}) : "") +
    (task.type === "journal" && mayStart ? link("journal","写日志","sm") : "") +
    ((started || mayStart) && !quiz && !testedReview && task.type !== "journal" ? action(started ? "task-complete" : "task-start", started ? "完成" : "开始",{value:task.id,css:"sm primary",write:true}) : "") +
    (mayLock ? action(task.locked ? "task-unlock" : "task-lock",task.locked ? "解锁" : "锁定",{value:task.id,css:"sm",write:true}) : "") +
    (!started && task.status === "overdue" && task.date <= controller.state.today && !(gate?.action === "resume" && gate.task_id === task.id) ?
      action("task-skip","移到重排",{value:task.id,css:"sm",write:true}) : "");
}
function taskRows(tasks, noTasks = "这一天没有学习任务。") {
  if (!tasks.length) return empty(noTasks);
  return `<ul class="task-list">${tasks.map(task => {
    const node = topic(taskTopic(task));
    const gate = task.date === controller.state.today && ["quiz","stage","review"].includes(task.type) &&
      ["planned","pending","started","in_progress","overdue"].includes(task.status) ? eligibilityFor(taskTopic(task)) : null;
    const note = gate?.task_id && gate.task_id !== task.id && ["immediate","review","resume"].includes(gate.action)
      ? "请从关联的测验任务进入。" : !gate && waitingForStudy(task) ? "请先完成关联学习。" : quizGateNote(gate);
    return `<li class="task"><div class="task-main"><p class="task-title">${h(TYPES[task.type] || task.type)} · ${h(topicName(taskTopic(task)))}</p>
      <div class="task-meta"><span>${h(task.start)}–${h(task.end)}</span><span>${duration(task)} 分钟</span><span>${h(TASK_LABELS[task.status] || task.status)}</span>${node ? topicBadges(node) : ""}</div>
      <div class="task-tags">${task.locked ? tag("已锁定") : ""}${task.conditional ? tag("前置验收后可开始","amber") : ""}${task.reason ? tag(task.reason) : ""}</div>
      ${controller.state.profile_mode === "coach" && task.why && task.why !== task.reason ? `<p class="quiet">为什么排它：${h(task.why)}</p>` : ""}
      ${note ? `<p class="quiet">${h(note)}</p>` : ""}</div><div class="task-actions">${taskActions(task)}</div></li>`;
  }).join("")}</ul>`;
}
function resourceLinks(ids) {
  const types = {documentation:"文档",video:"视频",pdf:"PDF",course:"网课"};
  const resources = previewCatalogue.resources.filter(item => ids.includes(item.knowledge_id));
  return resources.length ? `<ul class="res-list">${resources.map(res => `<li><a class="res" href="${h(res.url)}" target="_blank" rel="noopener noreferrer"><span class="res-kind">${h(types[res.type] || "资料")}</span><span class="res-title">${h(res.title)}</span><span class="res-go" aria-hidden="true">↗</span></a></li>`).join("")}</ul>` : empty("暂无匹配的预审资源。");
}
function homeView() {
  const {today,topics,goal,plan} = controller.state;
  const tasks = tasksFor(today);
  const nodes = topics.filter(t => goal?.scope?.includes(t.id));
  const mastered = nodes.filter(t => masteryState(t) === "mastered").length;
  const pct = nodes.length ? Math.round(mastered / nodes.length * 100) : 0;
  const flagged = topics.filter(t => reviewInfo(t).state === "due" || masteryState(t) === "weakened" ||
    ["resume","review","wait"].includes(eligibilityFor(t.id)?.action))
    .sort((a,b) => Number(!!eligibilityFor(b.id)) - Number(!!eligibilityFor(a.id)));
  const goals = `<div class="goal-panel"><div class="goal-line"><span>${h(goal?.stage || "尚未设置")}</span><strong class="goal-pct num">${pct}%</strong></div><div class="bar" role="progressbar" aria-label="具有掌握证据的阶段知识点比例" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div><p class="goal-sub">${mastered} / ${nodes.length} 个知识点已有掌握证据</p><ul class="goal-steps"><li><span class="k">期限</span><span>${h(goal?.due || "待设置")}</span></li><li><span class="k">最终目标</span><span>${h(goal?.final || "待设置")}</span></li></ul></div>`;
  const next = !goal?.stage ? link("settings","设置学习目标","primary") : homeQuizAction(tasks);
  return heading("今日学习", "从安排好的任务开始，按需复习，再用测验记录学习证据。", link("journal","写今日日志") + next, formatDate(today,{year:"numeric",month:"long",day:"numeric",weekday:"long"})) +
    `<div class="home-grid"><div class="section-stack home-column">
      ${panel("今日任务", taskRows(tasks), `${tasks.length} 项 · ${tasks.reduce((n,t) => n + duration(t),0)} 分钟`)}
      ${panel("计划调整依据", body(`<p>${h(blankReason())}</p><p class="quiet">${h(admissionNote())}</p><p>${link("replan","查看调整与版本")}</p>`), plan.version ? `V${plan.version}` : "待生成")}
      ${panel("推荐资源",resourceLinks([...new Set(tasks.slice(0,3).map(taskTopic))]))}
    </div><aside class="section-stack">
      ${panel("阶段目标",goals)}
      ${panel("待复习与复测",flagged.length ? flagged.slice(0,5).map(t => `<div class="block-row"><div class="row"><span>${h(t.name)}</span>${topicBadges(t)}</div>
        <p class="quiet">${h(quizGateNote(eligibilityFor(t.id)))}</p><div class="row"><button class="linklike quiet" type="button" data-action="node" data-value="${h(t.id)}">查看测验证据</button>${nextQuizAction(t.id)}</div></div>`).join("") : empty("暂无需处理的知识点。"))}
      ${panel("快捷操作", `<div class="quick">${link("path","学习路径")}${link("settings","设置空闲")}</div>`)}
    </aside></div>`;
}
const VIEWS = {home:homeView,path:pathView,account:accountView};
function main() {
  compactRail.addEventListener("change",() => openRail(false));
  $("#burger").onclick = () => openRail(true);
  $("#scrim").onclick = () => openRail(false);
  $("#drawerClose").onclick = () => closeNode(true);
  $("#collapseBtn").onclick = event => {
    const collapsed = $("#shell").classList.toggle("collapsed");
    event.target.textContent = collapsed ? "展开" : "— 收起侧栏";
    event.target.setAttribute("aria-expanded",String(!collapsed));
    $$(".nav-item").forEach(link => link.setAttribute("aria-label",ROUTES[link.dataset.route]));
  };
  document.addEventListener("keydown",event => {
    if (event.key === "Escape" && $("#sidebar").classList.contains("open")) {
      openRail(false);
      $("#burger").focus();
    } else if (event.key === "Escape" && !$("#dialog").open) closeNode(true);
  });
  window.addEventListener("hashchange",navigate);
  window.addEventListener("focus",() => {
    if (!standalone && controller.state && !controller.pending && !reloadingSession &&
        controller.state.account.status !== "deleted" && !$("#dialog").open) {
      void refreshEligibility(true);
    }
  });
  window.addEventListener("pageshow",event => {
    if (event.persisted && controller.session?.required) restartSession();
  });
  document.addEventListener("click",event => {
    if (event.target.closest(".nav-item") && $("#sidebar").classList.contains("open")) openRail(false);
    const button = event.target.closest("[data-action]");
    if (!button || button.disabled) return;
    const {action:name,value} = button.dataset;
    ACTIONS[name]?.(button,value);
  });
  document.addEventListener("submit",event => {
    const form = event.target;
    if (!form.dataset.form) return;
    event.preventDefault();
    const button = event.submitter ?? form.querySelector('[type="submit"]');
    perform(button, () => FORMS[form.dataset.form](new FormData(form),form));
  });
  if (standalone) {
    openApp(previewState);
    return;
  }
  void loadSession();
}
const ACTIONS = {
  node:(button,id) => openNode(id,button),
  "history-more":() => loadNodeHistory(controller.nodeHistory),
  "choose-task":() => {
    const first = $('.task [data-action="task-quiz"]');
    first?.scrollIntoView({block:"center"});
    first?.focus({preventScroll:true});
  },
  "sign-out":button => perform(button,async () => {
    await api("/session","DELETE");
    restartSession(true);
  })
};
const FORMS = {
  "sign-in":async (data,form) => {
    try {
      await api("/session","POST",{username:data.get("username"),password:data.get("password")});
    } finally {
      form.elements.password.value = "";
    }
    restartSession(true);
  }
};
window.addEventListener("DOMContentLoaded",main);
function planView() {
  const {today,plan} = controller.state;
  const selected = controller.date;
  const mode = controller.calendar;
  const start = mode === "week" ? moveDate(selected,1-weekDay(selected)) : mode === "month" ? selected.slice(0,7) + "-01" : selected;
  const days = mode === "week" ? 7 : mode === "month" ? Number(moveDate(moveMonth(start,1),-1).slice(-2)) : 1;
  const daysHtml = Array.from({length:days},(_,offset) => {
    const date = moveDate(start,offset);
    const tasks = tasksFor(date);
    return `<button type="button" class="cal-cell ${date === selected ? "sel" : ""} ${date === today ? "today" : ""}" aria-label="${h(formatDate(date))}，${tasks.length} 项任务" aria-pressed="${date === selected}" data-action="pick-date" data-value="${date}"><span class="c-num">${date.slice(-2)}${date === today ? " · 今" : ""}</span>
      ${tasks.length ? `<span class="c-bar" aria-hidden="true">${tasks.map(task => `<i class="${task.type === "review" ? "fog" : ""}"></i>`).join("")}</span><span class="c-note">${tasks.length} 项 · ${h(topicName(taskTopic(tasks[0])))}</span>` : ""}</button>`;
  }).join("");
  const before = mode === "month" ? '<div class="cal-cell blank out"></div>'.repeat(weekDay(start)-1) : "";
  const label = mode === "month" ? formatDate(start,{year:"numeric",month:"long"}) : mode === "week" ? `${formatDate(start)} 至 ${formatDate(moveDate(start,6))}` : formatDate(selected,{year:"numeric",month:"long",day:"numeric"});
  const calendar = `<section class="panel"><div class="cal-head"><h2 class="cal-month">${h(label)}</h2><div class="cal-nav">
    <button type="button" data-action="move-date" data-value="-1" aria-label="上一时段">‹</button><button type="button" class="cal-current" data-action="pick-date" data-value="${today}">今日</button><button type="button" data-action="move-date" data-value="1" aria-label="下一时段">›</button></div></div>
    ${mode === "day" ? taskRows(tasksFor(selected)) : `<div class="cal-dow">${DAYS.map(d => `<span>周${d}</span>`).join("")}</div><div class="cal-body">${before}${daysHtml}</div>`}</section>`;
  const slots = slotsOn(selected).map(slot => slot.join("–")).join("、");
  const daily = panel(mode === "day" ? "当日可用时间" : formatDate(selected,{month:"long",day:"numeric",weekday:"long"}),(mode === "day" ? "" : taskRows(tasksFor(selected))) +
    `<p class="free-note">${Object.hasOwn(controller.state.availability.exceptions,selected) ? "日期例外 · " : "每周重复 · "}${h(slots || "没有可用时间")}</p>`);
  const controls = `<div class="cal-ctrl"><div class="tabs" aria-label="日历视图">${Object.entries({day:"日",week:"周",month:"月"}).map(([id,text]) => `<button type="button" class="tab ${mode === id ? "active" : ""}" aria-pressed="${mode === id}" data-action="calendar-mode" data-value="${id}">${text}</button>`).join("")}</div></div>`;
  return heading("学习计划","按日、周或月浏览已发布任务。未排项目列在日历旁，调整前可查看影响。",link("settings","编辑可用时间")+link("replan","查看调整预览","primary"),`计划 V${plan.version}`) +
    controls + `<div class="plan-grid">${calendar}<aside class="section-stack">${daily}${panel("未排队列",backlogList(plan.backlog))}</aside></div>`;
}
function coverageLink(id) {
  const note = coverageNote(id);
  return note ? `<p class="quiet">${h(note.replace("下方资源","学习材料"))}</p>${action("node","查看材料",{value:id,css:"sm"})}` : "";
}
function backlogList(backlog) {
  return backlog.length ? backlog.map(row => `<div class="block-row"><p class="semibold">${h(topicName(row.knowledge_id || row.topic_id))}</p><p class="quiet">${h(row.reason)}</p>${coverageLink(row.knowledge_id || row.topic_id)}</div>`).join("") : empty("暂无未排项目。");
}
function previewContents(preview) {
  if (!preview) return body("<p class='quiet'>选择排程范围后生成预览。</p>");
  const rows = preview.tasks.map(t => `<tr><td>${h(t.date)}</td><td>${h(t.start)}–${h(t.end)}</td><td>${h(TYPES[t.type] || t.type)} · ${h(topicName(taskTopic(t)))}</td><td>${h(t.reason)}</td></tr>`).join("");
  const table = rows ? `<div class="table-wrap"><table><thead><tr><th scope="col">日期</th><th scope="col">时间</th><th scope="col">候选任务</th><th scope="col">理由</th></tr></thead><tbody>${rows}</tbody></table></div>` : "<p>当前范围无候选任务。</p>";
  const replaced = controller.state.tasks.filter(task => preview.replaced_task_ids?.includes(task.id));
  const differences = replaced.length ? `<details><summary>将被替换的旧任务（${replaced.length} 项）</summary><ul class="report-list">${replaced.map(task => `<li class="rl-item">${h(task.date)} ${h(task.start)} · ${h(topicName(taskTopic(task)))}</li>`).join("")}</ul></details>` : "";
  return body(`<p>${h(preview.explanation)}</p>${table}${differences}<p class="quiet">保留历史、完成、进行中和已锁定任务。发布前会重新校验版本与约束。</p>${action("publish","确认发布新版本",{css:"primary",write:true})}`);
}
function bindPreviewRange() {
  const form = $('[data-form="preview"]');
  form.oninput = form.onchange = () => {
    controller.previewOptions = {start:form.elements.start.value,horizon:form.elements.horizon.value};
    const publish = $('[data-action="publish"]');
    if (!publish) return;
    controller.preview = null;
    publish.disabled = true;
    publish.textContent = "范围已变更，请重新生成预览";
    publish.closest(".panel").querySelector(".panel-note").textContent = "已失效";
  };
}
function replanView() {
  const {today,plan} = controller.state;
  const preview = controller.preview;
  const queue = controller.state.tasks.filter(task => ["skipped","overdue","pending_replan"].includes(task.status));
  const queueRows = queue.length ? queue.map(t => `<div class="block-row"><div class="row"><strong>${h(topicName(taskTopic(t)))}</strong>${tag(TASK_LABELS[t.status],"amber")}</div><p class="quiet">${h(t.date)} · ${h(TYPES[t.type] || t.type)}</p></div>`).join("") : empty("暂无待调整任务。");
  const history = (plan.history || []).map(item => `<div class="block-row"><p class="semibold">V${h(item.version)} ${item.version === plan.version ? tag("当前","pine") : ""}</p><p class="quiet">${h(item.explanation)}</p></div>`).join("");
  const start = controller.previewOptions?.start || (controller.date >= today ? controller.date : today);
  const horizon = controller.previewOptions?.horizon || "week";
  const filters = `<form class="form" data-form="preview"><div class="field-inline"><div class="field"><label for="preview-start">起始日期</label><input id="preview-start" name="start" type="date" min="${today}" value="${h(start)}" required></div>
    <div class="field"><label for="horizon">调整范围</label><select id="horizon" name="horizon">${Object.entries({day:"日计划",week:"周计划",month:"月计划"}).map(([id,text]) => `<option value="${id}" ${id === horizon ? "selected" : ""}>${text}</option>`).join("")}</select></div></div><div><button class="btn primary" type="submit"${standalone ? " disabled" : ""}>生成调整预览</button></div></form>`;
  return heading("调整学习计划","先查看候选任务和未排事项，确认后才更新公开日历。",link("plan","返回学习计划"),`版本 V${plan.version}`) +
    `<div class="report-grid"><div class="section-stack">${panel("排程范围",filters)}${panel("候选变更",previewContents(preview),preview ? "待确认" : "")}</div><aside class="section-stack">${panel("调整依据",body(`<p>${h(blankReason())}</p>`))}${panel("未排队列",backlogList(preview?.backlog || plan.backlog))}${panel("版本历史",(history || empty("暂无版本")) + body(action("revert","撤销上次调整",{write:true})))}${panel("待调整任务",queueRows,`${queue.length} 项`)}</aside></div>`;
}

Object.assign(VIEWS,{plan:planView,replan:replanView});
Object.assign(ACTIONS,{
  "pick-date":(button,value) => { controller.date = value; render(); },
  "move-date":(button,value) => {
    const steps = Number(value);
    controller.date = controller.calendar === "month" ? moveMonth(controller.date,steps) : moveDate(controller.date,steps*(controller.calendar === "week" ? 7 : 1));
    render();
  },
  "calendar-mode":(button,value) => { controller.calendar = value; render(); },
  publish:button => perform(button,async () => {
    if (!controller.preview) return;
    const next = await api(`/plans/${encodeURIComponent(controller.preview.id)}/publish`,"POST",{});
    controller.preview = null;
    update(next,"已发布计划 V" + next.plan.version + "。");
  }),
  revert:button => perform(button,async () => {
    const next = await api("/plans/revert","POST",{});
    controller.preview = null;
    update(next,"已追加恢复版本 V" + next.plan.version + "。");
  })
});
for (const operation of ["start","complete","lock","unlock","skip","restudy"]) {
  ACTIONS["task-" + operation] = (button,id) => perform(button,() =>
    write("/tasks/" + encodeURIComponent(id),"PATCH",{action:operation},"任务已更新。"));
}
Object.assign(FORMS,{
  preview:async form => {
    const options = {start:form.get("start"),horizon:form.get("horizon")};
    controller.previewOptions = options;
    const preview = await api("/plans/preview","POST",options);
    if (options !== controller.previewOptions) return;
    controller.preview = preview;
    render();
    setMessage("已生成候选，确认后才会发布。");
  }
});

function fieldCheck(name, ids, chosen = []) {
  return `<div class="checkbox-list">${ids.map(id => `<label><input type="checkbox" name="${name}" value="${h(id)}"${chosen.includes(id) ? " checked" : ""}>${h(id)} ${h(topicName(id))}${name === "scope" && materialsOnly(id) ? " · 仅材料" : ""}</label>`).join("")}</div>`;
}
function journalView() {
  const {logs,today,topics} = controller.state;
  const current = logs.find(item => item.id === controller.journal);
  const cards = logs.map(row => `<button type="button" class="jr-item ${row === current ? "active" : ""}" data-action="journal-select" data-value="${h(row.id)}"><span class="jr-date">${h(row.date.slice(5))}</span><span class="jr-txt">${h(row.text)}</span></button>`).join("");
  const recent = panel("日志记录",`<div class="jr-list">${cards || empty("暂无学习日志。")}</div>`,`${logs.length} 条`);
  const editor = `<form class="form editor" data-form="journal">
    <div class="field"><label for="journalText">学习内容与困难</label><textarea id="journalText" name="text" maxlength="2000" required placeholder="例如，我会写 for 循环，但还会把 range 的结束值算进去。">${h(current?.text)}</textarea></div>
    <div class="field"><label for="journalMinutes">自报学习时长（分钟）</label><input type="number" id="journalMinutes" name="minutes" value="${h(current?.minutes || 0)}" min="0" max="1440" step="1" required></div>
    <fieldset class="field fieldset"><legend>关联知识点</legend>${fieldCheck("topic_ids",topics.map(t => t.id),current?.topic_ids)}</fieldset>
    <div class="form-actions"><button type="submit" class="btn primary"${standalone ? " disabled" : ""}>${current ? "保存修改" : "保存日志"}</button>
    ${current ? action("journal-delete","查看删除影响",{value:current.id,css:"danger",write:true}) : ""}</div>
  </form>`;
  const tags = current ? panel("确认困难标签",current.topic_ids.length ? `<form class="form" data-form="journal-tags">
    <fieldset class="field fieldset"><legend>勾选确实遇到困难的知识点</legend>${fieldCheck("topic_ids",current.topic_ids,current.confirmed_topic_ids)}</fieldset>
    <div><button type="submit" class="btn primary"${standalone ? " disabled" : ""}>保存确认</button></div>
    <p class="quiet">确认后可提高相应知识点的排程优先级，掌握度仍由测验证据计算。</p></form>` : empty("保存关联知识点后可确认困难。")) : "";
  return heading("学习日志","记录学习内容与自报时长。困难标签经你确认后才影响排程。",action("journal-new","新建日志",{css:"primary"})) +
    `<div class="journal-grid"><aside>${recent}</aside><div class="section-stack">${panel(current ? "编辑日志" : "写学习日志",editor,current?.date || today)}${tags}</div></div>`;
}
Object.assign(VIEWS,{journal:journalView});
Object.assign(ACTIONS,{
  "journal-select":(button,id) => { controller.journal = id; render(); $("#journalText").focus(); },
  "journal-new":() => { controller.journal = null; render(); $("#journalText").focus(); },
  "journal-delete":(button,id) => perform(button,() => deleteSingleJournal(id)),
  export:button => perform(button,requestExport),
  "export-refresh":button => perform(button,refreshAccountData),
  "export-download":(button,id) => perform(button,() => downloadExport(id)),
  "consent-scope":(button,scope) => perform(button,() => updateConsent(scope)),
  "request-delete":button => perform(button,requestAccountDeletion),
  "cancel-delete":button => perform(button,cancelAccountDeletion)
});
Object.assign(FORMS,{
  journal:async form => {
    const id = controller.journal;
    const data = {text:form.get("text"),minutes:Number(form.get("minutes")),topic_ids:form.getAll("topic_ids")};
    const next = await api(id ? "/journals/" + encodeURIComponent(id) : "/journals",id ? "PATCH" : "POST",data);
    controller.journal = id || next.logs[0]?.id;
    update(next,"日志已保存。");
  },
  "journal-tags":form => write(`/journals/${encodeURIComponent(controller.journal)}/tags`,"PATCH",{topic_ids:form.getAll("topic_ids")},"困难标签已更新。"),
  "delete-range":deleteJournalRange
});
// Only cache the learner's inputs. A reload always asks the server for the
// owned snapshot, deadline and any recorded result before displaying answers.
const QUIZ_STORAGE = "skillpath.quiz.";
const quizMemory = new Map();
function quizStorage(key,value) {
  const name = QUIZ_STORAGE + key;
  if (value !== undefined) {
    if (value == null) quizMemory.delete(name);
    else quizMemory.set(name,value);
  }
  try {
    if (value === undefined) return quizMemory.get(name) ?? JSON.parse(sessionStorage.getItem(name));
    if (value == null) sessionStorage.removeItem(name);
    else sessionStorage.setItem(name,JSON.stringify(value));
  } catch {
    // A restricted browser can still keep the draft until the tab is reloaded.
    return quizMemory.get(name);
  }
}
function clearQuizStorage() {
  quizMemory.clear();
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(QUIZ_STORAGE)) sessionStorage.removeItem(key);
    }
  } catch { /* Storage is unavailable. */ }
}
function clearDraft(id) {
  quizStorage("draft." + id,null);
  if (quizStorage("active") === id) quizStorage("active",null);
  const ids = (quizStorage("open") || []).filter(item => item !== id);
  quizStorage("open",ids.length ? ids : null);
}
function saveDraft(attempt,form) {
  const id = attempt.id;
  const values = new FormData(form);
  const answers = {};
  for (const question of attempt.questions) {
    if (values.has(question.id)) answers[question.id] = values.get(question.id);
  }
  quizStorage("draft." + id,{answers,confidence:values.get("confidence"),expires_at:attempt.expires_at});
}
function bindQuizForm() {
  const {attempt,result} = controller;
  const selector = $("#quizTopic");
  if (selector) selector.onchange = () => {
    controller.quizTopic = selector.value;
    render();
    $("#quizTopic").focus();
  };
  const form = $('[data-form="submit-quiz"]');
  if (!attempt || result || !form) return;
  const draft = quizStorage("draft." + attempt.id);
  for (const field of form.elements) {
    const value = field.name === "confidence" ? draft?.confidence : draft?.answers?.[field.name];
    if (value == null) continue;
    if (field.type === "radio") field.checked = field.value === value;
    else field.value = value;
  }
  form.oninput = form.onchange = () => saveDraft(attempt,form);
  if (window.coachUI) window.coachUI.coachRememberEditors(form);
  if (!draft) saveDraft(attempt,form);
}
function resetQuiz() {
  Object.assign(controller,{attempt:null,result:null,quizTask:null,quizReview:false,quizPractice:null});
  quizStorage("active",null);
}
function applySnapshot(attempt) {
  controller.attempt = attempt;
  controller.result = attempt.result || null;
  controller.quizTopic = attempt.topic_id;
  controller.quizMode = attempt.mode || controller.quizMode;
  controller.quizTask = attempt.task_id || null;
  controller.quizPractice = attempt.eligibility_reason === "targeted_practice" ? "targeted_practice" : null;
  controller.quizReview = Boolean(attempt.review_requested);
  if (attempt.result) clearDraft(attempt.id);
  else {
    quizStorage("active",attempt.id);
    const ids = quizStorage("open") || [];
    if (!ids.includes(attempt.id)) quizStorage("open",[...ids,attempt.id]);
  }
}
async function readSnapshot(id) {
  try {
    const snapshot = await api("/quizzes/" + encodeURIComponent(id));
    if (snapshot.id !== id) throw new Error("无法核对本人的试卷。");
    return snapshot;
  } catch (error) {
    if ([403,404,410].includes(error.status) || error.code === "quiz_expired") {
      clearDraft(id);
      if (controller.attempt?.id === id) resetQuiz();
      update(await api(statePath(controller.route)));
    }
    throw error;
  }
}
async function resumeQuiz(id) {
  const attempt = await readSnapshot(id);
  const state = await api(statePath(controller.route));
  if (reloadingSession) return;
  applySnapshot(attempt);
  receiveState(state);
  go("quiz");
}
async function restoreQuizOnLoad() {
  const id = quizStorage("active");
  if (!id || controller.route !== "quiz") return;
  controller.pending = true;
  try {
    const attempt = await readSnapshot(id);
    if (!reloadingSession && controller.route === "quiz") {
      applySnapshot(attempt);
      render();
      setMessage(attempt.result ? "已核对提交结果。" : "已恢复原卷，截止时间不变。");
    }
  } catch (error) {
    setMessage(error.message || "未能恢复原卷，请稍后重试。",true);
  } finally { controller.pending = false; }
}
function scheduleEligibilityRefresh() {
  clearTimeout(eligibilityTimer);
  if (standalone || controller.state.account.status === "deleted") return;
  const gates = Object.values(controller.state.quiz_eligibility || {});
  const dates = gates.map(gate => gate.action === "wait" ? gate.earliest_at : gate.expires_at);
  dates.push(moveDate(controller.state.today,1) + "T00:00:00+08:00");
  const ids = quizStorage("open") || [];
  for (const id of ids) dates.push(quizStorage("draft." + id)?.expires_at);
  if (controller.state.admission?.active) dates.push(controller.state.admission.expires_at);
  const times = dates.map(Date.parse).filter(Number.isFinite);
  if (!times.length) return;
  const delay = Math.min(2_147_483_647,Math.max(1000,Math.min(...times)-Date.now()-clockOffset+250));
  eligibilityTimer = setTimeout(refreshEligibility,delay);
}
async function refreshEligibility(onFocus = false) {
  if (controller.pending || reloadingSession) return scheduleEligibilityRefresh();
  const previous = controller.state;
  try {
    const activeRoute = controller.route;
    const state = await api(statePath(activeRoute));
    if (activeRoute !== controller.route) return scheduleEligibilityRefresh();
    if (previous !== controller.state || controller.pending) return scheduleEligibilityRefresh();
    if (controller.session?.required && state.account.name !== controller.session.username) return restartSession();
    const now = Date.parse(state.server_now) || Date.now()+clockOffset;
    let expired = false;
    for (const id of quizStorage("open") || []) {
      if (Date.parse(quizStorage("draft." + id)?.expires_at) < now) {
        clearDraft(id);
        if (controller.attempt?.id === id) {
          resetQuiz();
          expired = true;
        }
      }
    }
    if (onFocus && !expired && state.today === previous.today && state.revision === previous.revision &&
        JSON.stringify(state.account) === JSON.stringify(previous.account) && state.admission?.active === previous.admission?.active &&
        JSON.stringify(state.quiz_eligibility) === JSON.stringify(previous.quiz_eligibility)) {
      clockOffset = now - Date.now();
      return scheduleEligibilityRefresh();
    }
    if (controller.date === previous.today) controller.date = state.today;
    receiveState(state);
    if (["home","plan","report","path","quiz"].includes(controller.route) || JSON.stringify(state.account) !== JSON.stringify(previous.account)) {
      const drawerOpen = !$("#drawer").hidden;
      render();
      if (drawerOpen && !$("#drawer").hidden) openNode(controller.selectedNode);
      if (expired) setMessage("原卷已过期，草稿已清除。请查看当前测验资格。",true);
    } else scheduleEligibilityRefresh();
  } catch {
    if (!reloadingSession) eligibilityTimer = setTimeout(refreshEligibility,30_000);
  }
}
function openLinkedQuiz(id,mode,{taskId = null,review = false,practiceError = null} = {}) {
  if (controller.pending) return;
  resetQuiz();
  controller.quizMode = mode;
  controller.quizTopic = id;
  controller.quizTask = taskId;
  controller.quizReview = review;
  controller.quizPractice = practiceError;
  go("quiz");
}
function availableQuizTopics() {
  const {goal,quiz_topics} = controller.state;
  return controller.quizMode === "stage" ? quiz_topics.filter(id => goal?.scope?.includes(id)) : quiz_topics;
}
const QUIZ_REASON_LABELS = {
  review_interval_too_short:"距最近一次同主题站内接触不足 24 小时。",
  formal_immediate_required:"先完成本知识点的正式即时测验，再进行跨日复测。",
  formal_items_seen:"本题组已发过，暂无新的正式题组。",
  intervening_exposure:"发题后发生了同主题接触，本次归入练习。",
  no_prior_observed_exposure:"找不到可核对的同主题接触时间。"
};
function quizAnswer(value) {
  if (Array.isArray(value)) return `[${value.join(", ")}]`;
  if (value == null) return "—";
  return typeof value === "string" && !value.trim() ? "未作答" : value;
}
// Syntax only. Never compare an answer with a key or rewrite the saved text.
function answerFormatKnown(question, raw) {
  if (question.options || raw == null || !String(raw).trim()) return true;
  let text = String(raw).trim();
  const updated = question.rubric_version === "v2";
  if (updated) text = text.replace(/[０-９＋－]/g, ch =>
    String.fromCharCode(ch.charCodeAt(0) - 0xfee0)).replace(/[;；]/g,",");
  if (question.answer_kind === "integer") {
    return /^[+-]?[0-9]{1,12}\s*(?:次|条)?$/.test(text) || (updated && /^[零〇]\s*(?:次|条)?$/.test(text));
  }
  if (["空列表","空序列","没有任何值","没有值"].includes(text)) return true;
  if (updated && ["不生成任何整数","不生成任何值","没有元素","无元素"].includes(text)) return true;
  const right = {"[":"]","［":"］","【":"】","(":")","（":"）"}[text[0]];
  if (right && text.endsWith(right)) {
    text = text.slice(1,-1).trim();
    if (!text) return true;
  }
  return /^[+-]?[0-9]{1,12}(?:(?:\s*[,，、]\s*|\s+)[+-]?[0-9]{1,12})*$/.test(text);
}

function quizQuestion(question,index) {
  if (window.coachUI && question.kind && question.kind !== "predict_output") {
    return window.coachUI.coachQuestionMarkup(question,index);
  }
  const legend = `<legend class="q-stem">${index + 1}. ${h(question.text)}</legend>`;
  if (question.options) {
    const options = question.options.map((option,i) => `<label class="opt"><input required type="radio" name="${h(question.id)}" value="${i}"><span>${h(option)}</span></label>`).join("");
    return `<fieldset class="fieldset q-item">${legend}<div class="opts">${options}</div></fieldset>`;
  }
  const inputId = `quiz-answer-${index}`;
  const instruction = question.answer_kind === "integer_list" ? "按顺序填写整数，用逗号分隔。空序列写 []，留空表示未作答。" : "填写一个整数，可附单位“次”或“条”。";
  return `<fieldset class="fieldset q-item">${legend}<div class="field quiz-response">
    <label for="${inputId}">答案</label><input id="${inputId}" name="${h(question.id)}" type="text" maxlength="400" autocomplete="off" spellcheck="false" aria-describedby="${inputId}-format">
    <p id="${inputId}-format" class="quiet">${instruction}</p></div></fieldset>`;
}
function quizView() {
  const {attempt,result,quizMode,quizTask,quizReview,quizPractice} = controller;
  const modes = `<div class="quiz-cards" aria-label="测验类型">${Object.entries(MODES).map(([mode,[name,desc]]) => `<button type="button" class="quiz-card ${mode === quizMode ? "is-selected" : ""}" aria-pressed="${mode === quizMode}" data-action="quiz-mode" data-value="${mode}"><h2 class="panel-title">${h(name)}</h2><p>${h(desc)}</p></button>`).join("")}</div>`;
  const ids = availableQuizTopics();
  const todayTopics = tasksFor(controller.state.today).filter(t => ["quiz","review","stage"].includes(t.type)).map(taskTopic);
  const choice = ids.includes(controller.quizTopic) ? controller.quizTopic : ids.find(id => todayTopics.includes(id)) || ids[0];
  const linked = quizTask ? controller.state.tasks.find(task => task.id === quizTask) : null;
  const gate = eligibilityFor(choice);
  const taskReady = quizTask ? linked && taskQuizAvailable(linked) : !quizReview || !gate || gate.action === "review";
  const planned = Boolean(gate && (quizTask || quizReview));
  const formal = planned && gate.kind !== "fixed";
  const practiceOnly = !formal && !quizTask && !quizReview && unlinkedPractice(choice);
  const contextLabel = linked ? `关联计划任务 · ${TYPES[linked.type] || linked.type}` : quizReview ? "关联到期复习提醒" : quizPractice ? `错因 · ${quizErrorLabel(quizPractice)}` : "";
  const context = contextLabel ? `<div><p class="semibold">${h(controller.quizTopic)} · ${h(topicName(controller.quizTopic))}</p><p class="quiet">${h(contextLabel)}</p><input type="hidden" name="topic" value="${h(controller.quizTopic)}"></div>` : "";
  const selector = `<div class="field"><label for="quizTopic">选择本批知识点</label><select id="quizTopic" name="topic" required>${ids.map(id => `<option value="${h(id)}"${choice === id ? " selected" : ""}>${h(id)} ${h(topicName(id))}</option>`).join("")}</select></div>`;
  const controls = context || (ids.length ? selector : "");
  const description = formal ? `${quizReview || linked?.type === "review" ? "正式换题复测" : "正式即时测验"} · 3 题。领卷即记为已见，30 分钟内可续答，过期不补发。` :
    planned ? `${quizReview || linked?.type === "review" ? "同题基础复习" : "固定题即时测验"} · 3 题。达标仅代表固定题表现。` :
    gate || quizPractice ? `${quizPractice ? "针对性练习" : "普通练习"}只计练习表现。领卷或练习会产生同主题接触，可能延后复习或影响待交原卷。` :
      practiceOnly ? "请先完成关联学习。这里的练习不会完成计划中的测验。" :
      quizMode === "self" ? "自由练习，不完成计划任务。" : "普通测验，使用固定题目。";
  const signpost = !context && gate ? nextQuizAction(choice,"primary") : "";
  const resume = !context && !standalone ? (quizStorage("open") || []).filter(id =>
    !Object.values(controller.state.quiz_eligibility || {}).some(item => item.quiz_id === id))
    .map(id => action("resume-quiz","继续作答 · 截止 " + formatTime(quizStorage("draft." + id)?.expires_at),{value:id,css:"sm"})).join(" ") : "";
  const blocked = !taskReady || planned && gate.action === "resume";
  const button = blocked ? nextQuizAction(choice) + link("plan","查看计划","sm") :
    `<button class="btn${signpost ? "" : " primary"}" type="submit"${standalone ? " disabled" : ""}>${quizPractice ? "开始针对性练习" : practiceOnly ? "开始普通练习" : "开始测验"}</button>`;
  const select = controls ? `<form class="form" data-form="issue-quiz">${controls}
    ${gate ? `<p class="quiet">${h(quizGateNote(gate))}</p>` : ""}
    ${blocked ? "" : `<p class="quiet">${h(description)}</p>`}
    <div class="form-actions">${signpost}${button}</div>${resume ? `<div>${resume}</div>` : ""}</form>` : empty("当前模式没有已覆盖的知识点。请设置阶段范围，或选择其他模式。");
  const scope = panel("测验范围",select + body('<p class="quiet">正式换题覆盖 K09 循环与 K10 停止边界。复测须到复习日，且距最近同主题站内接触至少 24 小时。</p>'));
  let active = modes + scope;
  if (attempt && !result) {
    const questions = attempt.questions.map(quizQuestion).join("");
    const status = eligibilityFor(attempt.topic_id);
    const issueNote = [attempt.form_id,attempt.formal ? "正式题组，领卷已记为已见" : "",
      attempt.id === status?.quiz_id ? status.reason : "", QUIZ_REASON_LABELS[attempt.eligibility_reason],
      "答案暂存在本标签页，退出登录会清除草稿。"].filter(Boolean).join(" · ");
    const instructions = issueNote ? `<p class="quiet">${h(issueNote)}</p>` : "";
    const confidence = `<div class="field confidence-field"><label for="quizConfidence">提交前，你对这次答案有多大把握？（可选）</label><select id="quizConfidence" name="confidence"><option value="">暂不填写</option>${Object.entries(CONFIDENCE_LABELS).map(([id,label]) => `<option value="${id}">${h(label)}</option>`).join("")}</select></div>`;
    const title = quizPractice ? "针对性练习" : attempt.formal ? (quizReview || linked?.type === "review" ? "正式换题复测" : "正式即时测验") :
      attempt.foundation_stage ? (attempt.review_requested || linked?.type === "review" ? "同题基础复习" : "固定题即时测验") : MODES[quizMode][0];
    active = panel(topicName(attempt.topic_id) + " · " + title,`<form class="form quiz-body" data-form="submit-quiz" autocomplete="off">${instructions}${questions}${confidence}<div><button class="btn primary" type="submit">提交作答</button></div></form>`,attempt.expires_at ? "截止 " + beijingTime(attempt.expires_at) : `${attempt.questions.length} 题`);
  } else if (attempt && result) {
    const node = topic(attempt.topic_id);
    const rows = attempt.questions.map((q,i) => {
      const score = result.results.find(row => row.id === q.id);
      const version = q.version ? `<p class="quiet">${h(q.id)} · ${h(q.version)}</p>` : "";
      const error = score.error_tag ? `<p class="quiet">${h(quizErrorLabel(score.error_tag))}</p>` : "";
      return `<tr><td>${i + 1}. ${h(q.text)}${version}</td>
        <td class="quiz-answer">${h(quizAnswer(q.options ? q.options[score.selected] : score.first_response))}</td>
        <td>${h(quizAnswer(q.options ? q.options[score.correct_option] : score.expected))}</td><td>${score.needs_review ? "待复核（暂未得分）" : score.error_tag === "no_response" ? "漏答" : score.correct ? "正确" : "错误"}${error}${score.rubric_version ? `<small class="quiet"> 评分 ${h(score.rubric_version)}</small>` : ""}</td></tr>`;
    }).join("");
    const table = `<div class="table-wrap"><table><thead><tr><th scope="col">题目</th><th scope="col">首次作答</th><th scope="col">正确答案</th><th scope="col">判定</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    const signal = result.measurement ? `<div class="row"><p class="quiet">本批分类 ${tag(MEASUREMENT_LABELS[result.measurement] || "练习表现",result.measurement === "delayed" ? "pine" : "")}</p>${result.confidence ? `<p class="quiet">作答前信心 · ${h(CONFIDENCE_LABELS[result.confidence])}</p>` : ""}</div>` : "";
    const formalNote = attempt.form_id ? [attempt.form_id, result.formal ? "纳入正式证据" : "练习记录", attempt.seen_before === true ? "本档案已发过" : attempt.seen_before === false ? "本档案此前未发过，站外接触未知" : null, attempt.hinted === true ? "有站内提示" : attempt.hinted === false ? "无站内提示" : "站内提示记录待核对"].filter(Boolean).join(" · ") : "";
    const evidence = [formalNote,QUIZ_REASON_LABELS[result.measurement_reason]].filter(Boolean).map(detail => `<p class="quiet">${h(detail)}</p>`).join("");
    active = panel("测验结果",body(`<div class="row"><p class="result-score num">${h(result.correct)} / ${h(result.total)}</p>${topicBadges(node)}</div>${signal}${evidence}${table}<div class="form-actions">${action("node","查看证据轨迹",{value:node.id})}${link("report","查看月报")}</div>`));
    if (window.coachUI && result.results?.some(row => row.explanation !== undefined || row.tests !== undefined)) {
      active += window.coachUI.coachFeedbackMarkup(attempt, result);
    }
  }
  const exit = attempt ? action("quiz-reset",result ? "返回测验选择" : "暂离测验") : "";
  return heading("测验中心","提交后可查看答题结果、掌握度和独立的复习提醒。",exit) + `<div class="section-stack">${active}</div>`;
}
function slotText(slots) {
  return (slots || []).map(([start,end]) => start + "–" + end).join(", ");
}
function parseSlots(value) {
  const text = String(value || "").trim();
  if (!text) return [];
  return text.split(/[,，;；\n]/).map(segment => {
    const slot = segment.trim().match(/^(\d\d:\d\d)\s*[-–—~至]\s*(\d\d:\d\d)$/);
    if (!slot) throw new Error("可用时间格式为 HH:MM–HH:MM，多段以逗号分隔。");
    return [slot[1],slot[2]];
  });
}
function settingsView() {
  const {goal,availability,topics,today} = controller.state;
  const goals = `<form class="form" data-form="goal">
    <div class="field"><label for="finalGoal">最终目标</label><input id="finalGoal" name="final" required maxlength="240" value="${h(goal?.final)}"></div>
    <div class="field"><label for="stageGoal">阶段目标</label><input id="stageGoal" name="stage" required maxlength="120" value="${h(goal?.stage)}"></div>
    <div class="field"><label for="goalDue">预计验收日期</label><input id="goalDue" name="due" type="date" required value="${h(goal?.due)}"></div>
    <fieldset class="field fieldset"><legend>阶段知识点</legend><p class="quiet">仅材料的知识点可以浏览。需要这些前置成绩的任务暂时无法自动解锁。</p>${fieldCheck("scope",topics.map(row => row.id),goal?.scope)}</fieldset>
    <div class="form-actions"><button class="btn primary" type="submit"${standalone ? " disabled" : ""}>保存目标</button>${action("clear-goal","清除目标",{write:true})}</div>
  </form>`;
  const weekly = `<form class="form" data-form="weekly">
    <p class="quiet">输入多个区间时，用逗号分隔。留空表示该日无可用时间。</p>
    <div class="field-inline">${DAYS.map((day,index) => `<div class="field"><label for="weekday${index+1}">周${day}</label><input id="weekday${index+1}" name="${index+1}" value="${h(slotText(availability.weekly[index+1]))}" placeholder="19:00–20:00"></div>`).join("")}</div>
    <div><button class="btn primary" type="submit"${standalone ? " disabled" : ""}>保存每周时间</button></div>
  </form>`;
  const exceptions = Object.entries(availability.exceptions).sort().map(([date,slots]) => `<div class="block-row row"><div><p class="semibold">${h(date)}</p><p class="quiet">${h(slotText(slots) || "全天不可用")}</p></div>${action("remove-exception","移除例外",{value:date,css:"sm",write:true})}</div>`).join("");
  const nonRecurring = `<form class="form" data-form="exception">
    <p class="quiet">同日例外覆盖重复设置。时段留空表示当天不可用。</p>
    <div class="field"><label for="exceptionDay">日期</label><input required type="date" id="exceptionDay" name="date" value="${h(today)}"></div>
    <div class="field"><label for="exceptionSlots">可用时段</label><input id="exceptionSlots" name="slots" placeholder="19:00–20:00"></div>
    <div><button class="btn primary" type="submit"${standalone ? " disabled" : ""}>保存日期例外</button></div>
  </form>`;
  return heading("目标与时间","设置阶段范围和可用时间，再预览排程。诊断自测可按需开始。",link("quiz","可选诊断自测")+link("replan","进入排程预览","primary")) +
    `<div class="home-grid"><div class="section-stack">${panel("学习目标",goals)}${panel("每周可用时间",weekly)}</div><aside>${panel("日期例外",nonRecurring + exceptions)}</aside></div>`;
}

Object.assign(VIEWS,{quiz:quizView,settings:settingsView,report:reportView});
Object.assign(ACTIONS,{
  "coach-run":(button,id) => { if (window.coachUI) window.coachUI.coachRun(button,id); },
  "coach-remediation":(button,id) => { if (window.coachUI) window.coachUI.coachStartRemediation(button,id); },
  "coach-practice":(button,id) => { if (window.coachUI && id) window.coachUI.coachStartRemediation(button,id); },
  "quiz-mode":(button,mode) => { if (!controller.pending) { resetQuiz(); controller.quizMode = mode; render(); } },
  "quiz-reset":() => { if (!controller.pending) { resetQuiz(); render(); } },
  "resume-quiz":(button,id) => perform(button,() => resumeQuiz(id)),
  "topic-quiz":(button,id) => openLinkedQuiz(id,"self"),
  "due-quiz":(button,id) => {
    const gate = eligibilityFor(id);
    if (gate?.task_id) return ACTIONS["task-quiz"](button,gate.task_id);
    openLinkedQuiz(id,"daily",{review:true});
  },
  "practice-quiz":(button,id) => openLinkedQuiz(id,"self",{practiceError:button.dataset.practiceError}),
  "task-quiz":(button,id) => {
    const task = controller.state.tasks.find(row => row.id === id);
    if (!task || !taskQuizAvailable(task)) return;
    const gate = eligibilityFor(taskTopic(task));
    if (gate?.action === "resume") return perform(button,() => resumeQuiz(gate.quiz_id));
    openLinkedQuiz(taskTopic(task),task.type === "stage" ? "stage" : "daily",{taskId:id});
  },
  "clear-goal":button => perform(button,() => write("/goals","PUT",{stage:"",final:"",due:null,scope:[]},"学习目标已清除。","goal")),
  "remove-exception":(button,date) => perform(button,() => {
    const next = structuredClone(controller.state.availability);
    delete next.exceptions[date];
    return write("/availability","PUT",next,"已移除日期例外，恢复重复设置。");
  })
});
Object.assign(FORMS,{
  "issue-quiz":async form => {
    controller.quizTopic = form.get("topic");
    const data = {topic_id:controller.quizTopic,mode:controller.quizMode};
    const gate = eligibilityFor(data.topic_id);
    if (controller.quizTask) data.task_id = controller.quizTask;
    if (controller.quizReview) data.review = true;
    if (gate && gate.kind !== "fixed" && (data.task_id || data.review)) data.formal = true;
    else if (!data.task_id && !data.review && unlinkedPractice(data.topic_id)) data.mode = "self";
    if (controller.quizPractice) data.practice_error = controller.quizPractice;
    const key = "issue." + JSON.stringify(data);
    data.request_id = quizStorage(key) || Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2,"0")).join("");
    quizStorage(key,data.request_id);
    let attempt;
    try {
      attempt = await api("/quizzes","POST",data);
    } catch (error) {
      if (!error.status || error.status >= 500) throw new Error("发题结果未确认。请在这里重试，将核对同一次发题。");
      quizStorage(key,null);
      if ([409,410].includes(error.status)) update(await api(statePath(controller.route)));
      throw error;
    }
    if (reloadingSession) return;
    quizStorage(key,null);
    applySnapshot(attempt);
    controller.preview = null;
    try { receiveState(await api(statePath(controller.route))); }
    catch { /* The newly issued snapshot remains usable offline. */ }
    render();
  },
  "submit-quiz":async (form,element) => {
    const attempt = controller.attempt;
    const id = attempt.id;
    const answers = Object.fromEntries(attempt.questions
      .filter(question => form.has(question.id)).map(question => [question.id,question.options ? Number(form.get(question.id)) : form.get(question.id)]));
    const unclear = attempt.questions.flatMap((q,index) => (q.kind && q.kind !== "predict_output") || answerFormatKnown(q,answers[q.id]) ? [] : [index+1]);
    if (unclear.length && !await confirmAccountAction("请核对答案格式",
      `<p>第 ${unclear.join("、")} 题的格式可能无法自动识别。只写整数或按顺序用逗号分隔的整数，空序列写 []。</p><p>继续提交会保留原文。未识别的答案计入题数，暂不得分，需另行复核。</p>`,"仍然提交")) {
      element.elements.namedItem(attempt.questions[unclear[0]-1].id)?.focus();
      return;
    }
    const missing = attempt.questions.flatMap((question,index) => String(answers[question.id] ?? "").trim() ? [] : [index+1]);
    if (missing.length && !await confirmAccountAction("还有未作答的题目",
      `<p>第 ${missing.join("、")} 题留空。确认提交后，空白将按未作答计入本批题数，首答不可修改。</p>`,"仍然提交")) {
      element.elements.namedItem(attempt.questions[missing[0]-1].id)?.focus();
      return;
    }
    saveDraft(attempt,element);
    const confidence = form.get("confidence");
    const data = confidence ? {answers,confidence} : {answers};
    let result;
    let priorSubmission = false;
    try {
      result = await api(`/quizzes/${encodeURIComponent(id)}/submit?view=home`,"POST",data);
    } catch (error) {
      if (reloadingSession) return;
      // A dropped response is not proof of failure. Never issue another form.
      const snapshot = await readSnapshot(id).catch(checkError => {
        if (!checkError.status || checkError.status >= 500) throw new Error("暂时无法核对提交结果，已保留草稿。网络恢复后请在原卷重试。");
        throw checkError;
      });
      result = snapshot.result;
      priorSubmission = error.status === 409 && Boolean(result);
      if (!result) throw new Error(error.status ? error.message : "尚未查到提交结果。草稿已保留，请在原卷重试。");
    }
    if (reloadingSession) return;
    controller.result = result;
    clearDraft(id);
    if (window.coachUI && result.remediation_resolved != null && controller.remediationId) {
      if (result.state) update(result.state, result.remediation_resolved ? "复测通过，矫正已完成。" : "复测未通过，可再来一轮。");
      else render();
      return;
    }
    if (result.state) update(result.state,"测验已提交，可查看结果和证据。");
    else {
      render();
      update(await api(statePath(controller.route)),priorSubmission ? "此卷已有成绩。本次修改未保存，以下为首次提交结果。" : "已核对原卷的提交结果。");
    }
  },
  goal:form => {
    const goal = {stage:form.get("stage").trim(),final:form.get("final").trim(),due:form.get("due"),scope:form.getAll("scope")};
    if (!goal.stage || !goal.final || !goal.scope.length) throw new Error("请填写两个目标，并至少选择一个阶段知识点。");
    return write("/goals","PUT",goal,"目标已保存，可进入排程预览。","goal");
  },
  weekly:form => {
    const weekly = Object.fromEntries(DAYS.map((_,index) => [index+1,parseSlots(form.get(String(index+1)))]));
    return write("/availability","PUT",{weekly,exceptions:controller.state.availability.exceptions},"每周可用时间已保存。","weekly");
  },
  exception:form => {
    const next = structuredClone(controller.state.availability);
    next.exceptions[form.get("date")] = parseSlots(form.get("slots"));
    return write("/availability","PUT",next,"日期例外已保存。","exception");
  }
});
