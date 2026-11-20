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
  self:["自由自测","从演示题库选择知识点，查看答题结果和证据。"]
};
const standalone = location.protocol === "file:";
const controller = {
  state:null, route:"home", date:null, calendar:"month", pending:false, preview:null, reportTopic:null,
  journal:null, quizMode:"daily", quizTopic:"", quizTask:null, quizReview:false, attempt:null, result:null, exports:new Map(), selectedNode:null
};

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
const badge = key => `<span class="status-dot"><i class="dot ${Object.hasOwn(LABELS,key) ? key : "unassessed"}" aria-hidden="true"></i>${h(LABELS[key] || LABELS.unassessed)}</span>`;
const masteryState = node => node.mastery_state || node.core_state || (node.state === "due" ? "mastered" : node.state);
function reviewInfo(node) {
  if (node.review) return node.review;
  const state = node.state === "due" ? "due" : node.next_review_at ? "scheduled" : "unscheduled";
  return {state,next_review_at:node.next_review_at};
}
function reviewBadge(state) {
  return `<span class="status-dot"><i class="review-dot review-${Object.hasOwn(REVIEW_LABELS,state) ? state : "unscheduled"}" aria-hidden="true"></i>${h(REVIEW_LABELS[state] || REVIEW_LABELS.unscheduled)}</span>`;
}
const topicBadges = node => `<span class="topic-badges">${badge(masteryState(node))}${reviewBadge(reviewInfo(node).state)}</span>`;
const link = (target, text, css = "") => `<a class="btn stack-link ${css}" href="#${target}">${h(text)}</a>`;
const action = (id, text, opts = {}) => `<button type="button" class="btn ${opts.css || ""}" data-action="${id}"${opts.value == null ? "" : ` data-value="${h(opts.value)}"`}${opts.write && standalone ? " disabled" : ""}>${h(text)}</button>`;
const empty = text => `<p class="empty">${h(text)}</p>`;
const panel = (title, body, note = "") => `<section class="panel"><header class="panel-head"><h2 class="panel-title">${h(title)}</h2>${note ? `<span class="panel-note">${h(note)}</span>` : ""}</header>${body}</section>`;
const body = html => `<div class="panel-body">${html}</div>`;
const heading = (title, desc, actions = "", eyebrow = "") => `<header class="page-head page-head-row"><div>${eyebrow ? `<p class="page-eyebrow">${h(eyebrow)}</p>` : ""}<h1 class="page-title">${h(title)}</h1><p class="page-desc">${h(desc)}</p></div>${actions ? `<div class="acts">${actions}</div>` : ""}</header><p class="feedback page-feedback" id="message" role="status"></p>`;

function setMessage(message, error = false) {
  const surface = $("#message");
  if (!surface) return;
  surface.textContent = message;
  surface.classList.toggle("error", error);
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("on");
  clearTimeout(setMessage.timer);
  setMessage.timer = setTimeout(() => toast.classList.remove("on"), 3400);
}
async function api(path, method = "GET", data) {
  const response = await fetch("/api" + path, {
    method,
    ...(data === undefined ? {} : {headers:{"Content-Type":"application/json"},body:JSON.stringify(data)})
  });
  const value = await response.json();
  if (!response.ok) throw Object.assign(new Error(value.error?.message || `请求失败（${response.status}）`),{status:response.status});
  return value;
}
async function perform(trigger, operation) {
  if (standalone || controller.pending) return;
  controller.pending = true;
  trigger.disabled = true;
  try {
    await operation();
  } catch (error) {
    setMessage(error.message || "连接失败，请重试。", true);
  } finally {
    trigger.disabled = false;
    controller.pending = false;
  }
}
function update(state, message) {
  controller.state = state;
  if (Array.isArray(state.exports)) controller.exports = new Map(state.exports.map(job => [job.id,job]));
  render();
  if (message) setMessage(message);
}
async function write(path, method, data, message) {
  update(await api(path, method, data), message);
}
function openRail(isOpen) {
  $("#sidebar").classList.toggle("open", isOpen);
  $("#scrim").classList.toggle("on", isOpen);
  $("#burger").setAttribute("aria-expanded", String(isOpen));
}
function closeNode(restore = false) {
  const drawer = $("#drawer");
  if (drawer.hidden) return;
  drawer.classList.remove("open");
  drawer.hidden = true;
  if (restore) controller.nodeTrigger?.focus();
}
function go(route) {
  if (location.hash !== "#" + route) location.hash = route;
  else navigate();
}
function navigate() {
  const hash = location.hash.slice(1);
  const canonical = LEGACY_ROUTES[hash] || hash;
  const route = Object.hasOwn(ROUTES,canonical) ? canonical : "home";
  if (!controller.state) return;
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
  const railPage = active === "replan" ? "plan" : active;
  $(".u-name").textContent = state.account.name || "演示学习者";
  $(".u-goal").textContent = state.goal?.stage || "SkillPath";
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
function taskActions(task) {
  const done = ["completed","done","cancelled","replanned","skipped"].includes(task.status);
  if (done) return action("node","查看知识点",{value:taskTopic(task),css:"sm"});
  const started = ["in_progress","started"].includes(task.core_status || task.status);
  const mayStart = task.date === controller.state.today && ["planned","pending","overdue"].includes(task.status);
  const localClock = new Intl.DateTimeFormat("en-GB",{hour:"2-digit",minute:"2-digit",hourCycle:"h23",timeZone:"Asia/Shanghai"}).format(new Date());
  const future = task.date > controller.state.today || (task.date === controller.state.today && task.start > localClock);
  const mayLock = future && ["planned","pending"].includes(task.status);
  const quiz = ["quiz","stage"].includes(task.type);
  return action("node","要点",{value:taskTopic(task),css:"sm"}) +
    (quiz && mayStart ? action("task-quiz","开始测验",{value:task.id,css:"sm primary"}) : "") +
    (task.type === "review" && (mayStart || started) && controller.state.quiz_topics.includes(taskTopic(task)) ? action("task-quiz","复测",{value:task.id,css:"sm"}) : "") +
    (task.type === "journal" && mayStart ? link("journal","写日志","sm") : "") +
    ((started || mayStart) && !quiz && task.type !== "journal" ? action(started ? "task-complete" : "task-start", started ? "完成" : "开始",{value:task.id,css:"sm primary",write:true}) : "") +
    (mayLock ? action(task.locked ? "task-unlock" : "task-lock",task.locked ? "解锁" : "锁定",{value:task.id,css:"sm",write:true}) : "") +
    (!started && task.status === "overdue" && task.date <= controller.state.today ? action("task-skip","移到重排",{value:task.id,css:"sm",write:true}) : "");
}
function taskRows(tasks, noTasks = "这一天没有学习任务。") {
  if (!tasks.length) return empty(noTasks);
  return `<ul class="task-list">${tasks.map(task => {
    const node = topic(taskTopic(task));
    return `<li class="task"><div class="task-main"><p class="task-title">${h(TYPES[task.type] || task.type)} · ${h(topicName(taskTopic(task)))}</p>
      <div class="task-meta"><span>${h(task.start)}–${h(task.end)}</span><span>${duration(task)} 分钟</span><span>${h(TASK_LABELS[task.status] || task.status)}</span>${node ? topicBadges(node) : ""}</div>
      <div class="task-tags">${task.locked ? tag("已锁定") : ""}${task.conditional ? tag("前置验收后可开始","amber") : ""}${task.reason ? tag(task.reason) : ""}</div></div><div class="task-actions">${taskActions(task)}</div></li>`;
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
  const flagged = topics.filter(t => reviewInfo(t).state === "due" || masteryState(t) === "weakened");
  const goals = `<div class="goal-panel"><div class="goal-line"><span>${h(goal?.stage || "尚未设置")}</span><strong class="goal-pct num">${pct}%</strong></div><div class="bar" role="progressbar" aria-label="具有掌握证据的阶段知识点比例" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div><p class="goal-sub">${mastered} / ${nodes.length} 个知识点已有掌握证据</p><ul class="goal-steps"><li><span class="k">期限</span><span>${h(goal?.due || "待设置")}</span></li><li><span class="k">最终目标</span><span>${h(goal?.final || "待设置")}</span></li></ul></div>`;
  return heading("今日学习", "从安排好的任务开始，按需复习，再用测验记录学习证据。", link("journal","写今日日志") + link("quiz","开始今日测验","primary"), formatDate(today,{year:"numeric",month:"long",day:"numeric",weekday:"long"})) +
    `<div class="home-grid"><div class="section-stack home-column">
      ${panel("今日任务", taskRows(tasks), `${tasks.length} 项 · ${tasks.reduce((n,t) => n + duration(t),0)} 分钟`)}
      ${panel("计划调整依据", body(`<p>${h(blankReason())}</p><p>${link("replan","查看调整与版本")}</p>`), plan.version ? `V${plan.version}` : "待生成")}
      ${panel("推荐资源",resourceLinks([...new Set(tasks.slice(0,3).map(taskTopic))]))}
    </div><aside class="section-stack">
      ${panel("阶段目标",goals)}
      ${panel("待复习与复测",flagged.length ? flagged.slice(0,5).map(t => `<div class="block-row"><div class="row"><span>${h(t.name)}</span>${topicBadges(t)}</div><button class="linklike quiet" type="button" data-action="node" data-value="${h(t.id)}">查看测验证据</button></div>`).join("") : empty("暂无需处理的知识点。"))}
      ${panel("快捷操作", `<div class="quick">${link("path","学习路径")}${link("settings","设置空闲")}</div>`)}
    </aside></div>`;
}
function exportJobs() {
  if (!controller.exports.size) return "";
  const statuses = {pending:"等待处理",running:"准备中",ready:"可以下载",failed:"导出失败",expired:"已过期",invalidated:"已失效"};
  return [...controller.exports.values()].reverse().map(job => `<div class="row export-job">
    <span class="quiet">导出包 · ${h(statuses[job.status] || job.status)}</span>
    ${job.status === "ready" && job.download_url ? `<a class="btn sm" href="/api/exports/${encodeURIComponent(job.id)}/download">下载 ZIP</a>` : ""}
  </div>`).join("");
}
function accountView() {
  const {account,today} = controller.state;
  if (account.status === "deleted") {
    return heading("账户已注销","该演示账户已完成注销。") + panel("账户状态",body("<p>个人数据已清理。</p>"));
  }
  const pending = account.status === "pending_deletion";
  const exportPanel = panel("导出我的数据",body(`<p>申请后生成 ZIP，包含个人数据的 JSON 和 CSV 文件。可在这里查看进度与下载。</p><div class="row">${action("export","申请导出",{css:"primary",write:true})}<span class="quiet">范围含目标、空闲、日志、测验、计划和报告</span></div><div id="exportJobs">${exportJobs()}</div>`));
  const deletePanel = panel("按日期删除学习日志", `<form class="form" data-form="delete-range">
    <p class="quiet">删除起止日期内的日志及其确认过的困难标签。后续排程与当月日志统计会更新，测验证据保留。</p>
    <div class="field-inline"><div class="field"><label for="deleteFrom">起始日期</label><input required type="date" id="deleteFrom" name="start" max="${h(today)}"></div><div class="field"><label for="deleteTo">结束日期</label><input required type="date" id="deleteTo" name="end" max="${h(today)}"></div></div>
    <div class="row"><button type="submit" class="btn danger"${standalone ? " disabled" : ""}>删除区间日志</button>${link("journal","查看或删除单条日志")}</div></form>`);
  const consentPanel = panel("模型调用授权",body(`<div class="row"><p class="semibold">${account.ai_consent ? "已开启" : "已关闭"}</p>${action("consent",account.ai_consent ? "撤销授权" : "开启授权",{write:true})}</div><p class="quiet">撤销后禁止新的模型调用，已保存结果保留。当前本地原型使用规则与预审内容。</p>`));
  const privacyPanel = panel("数据保留",body(`<p class="quiet">学习日志可随时删除。测验作答与分数用于计算掌握状态，在账户注销时一并处理。</p>`));
  const status = pending ? `<p class="semibold">冷静期进行中</p><p>预计清理时间 ${h(formatTime(account.deletion_due_at))}。在此之前可继续使用，也可取消注销。</p>${action("cancel-delete","取消注销",{write:true})}` :
    `<p class="quiet">确认申请后进入 7 天冷静期，期间可撤销。到期按注销流程清理账户与个人数据。</p>${action("request-delete","申请注销账户",{css:"danger",write:true})}`;
  return heading("账户与数据","管理数据导出、日志删除、模型授权与账户注销。","","个人数据") +
    `<div class="report-grid"><div class="section-stack">${exportPanel}${deletePanel}</div><aside class="section-stack">${consentPanel}${privacyPanel}${panel("注销账户",body(status),pending ? "已申请" : "")}</aside></div>`;
}

const VIEWS = {home:homeView,path:pathView,account:accountView};
function main() {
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
  document.addEventListener("click",event => {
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
    controller.state = previewState;
    controller.date = previewState.today;
    navigate();
    return;
  }
  api("/state").then(state => {
    controller.state = state;
    controller.date = state.today;
    for (const job of state.exports || []) {
      controller.exports.set(job.id,job);
      void watchExport(job);
    }
    navigate();
  }).catch(error => {
    $("#view").innerHTML = panel("暂时无法连接",body(`<p>${h(error.message)}</p><p>请启动本地服务后刷新页面。</p>`));
  });
}
const ACTIONS = {node:(button,id) => openNode(id,button)};
const FORMS = {};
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
function backlogList(backlog) {
  return backlog.length ? backlog.map(row => `<div class="block-row"><p class="semibold">${h(topicName(row.knowledge_id || row.topic_id))}</p><p class="quiet">${h(row.reason)}</p></div>`).join("") : empty("暂无未排项目。");
}
function previewContents(preview) {
  if (!preview) return body("<p class='quiet'>选择排程范围后生成预览。</p>");
  const rows = preview.tasks.map(t => `<tr><td>${h(t.date)}</td><td>${h(t.start)}–${h(t.end)}</td><td>${h(TYPES[t.type] || t.type)} · ${h(topicName(taskTopic(t)))}</td><td>${h(t.reason)}</td></tr>`).join("");
  const table = rows ? `<div class="table-wrap"><table><thead><tr><th scope="col">日期</th><th scope="col">时间</th><th scope="col">候选任务</th><th scope="col">理由</th></tr></thead><tbody>${rows}</tbody></table></div>` : "<p>当前范围无候选任务。</p>";
  const replaced = controller.state.tasks.filter(task => preview.replaced_task_ids?.includes(task.id));
  const differences = replaced.length ? `<details><summary>将被替换的旧任务（${replaced.length} 项）</summary><ul class="report-list">${replaced.map(task => `<li class="rl-item">${h(task.date)} ${h(task.start)} · ${h(topicName(taskTopic(task)))}</li>`).join("")}</ul></details>` : "";
  return body(`<p>${h(preview.explanation)}</p>${table}${differences}<p class="quiet">保留历史、完成、进行中和已锁定任务。发布前会重新校验版本与约束。</p>${action("publish","确认发布新版本",{css:"primary",write:true})}`);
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
for (const operation of ["start","complete","lock","unlock","skip"]) {
  ACTIONS["task-" + operation] = (button,id) => perform(button,() =>
    write("/tasks/" + encodeURIComponent(id),"PATCH",{action:operation},"任务已更新。"));
}
Object.assign(FORMS,{
  preview:async form => {
    controller.previewOptions = {start:form.get("start"),horizon:form.get("horizon")};
    controller.preview = await api("/plans/preview","POST",controller.previewOptions);
    render();
    setMessage("已生成候选，确认后才会发布。");
  }
});

function fieldCheck(name, ids, chosen = []) {
  return `<div class="checkbox-list">${ids.map(id => `<label><input type="checkbox" name="${name}" value="${h(id)}"${chosen.includes(id) ? " checked" : ""}>${h(id)} ${h(topicName(id))}</label>`).join("")}</div>`;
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
    ${current ? action("journal-delete","删除本条日志",{value:current.id,css:"danger",write:true}) : ""}</div>
    ${current ? `<p class="quiet">删除日志同时撤销该条日志确认的困难标签，并更新后续排程和当月统计。</p>` : ""}
  </form>`;
  const tags = current ? panel("确认困难标签",current.topic_ids.length ? `<form class="form" data-form="journal-tags">
    <fieldset class="field fieldset"><legend>勾选确实遇到困难的知识点</legend>${fieldCheck("topic_ids",current.topic_ids,current.confirmed_topic_ids)}</fieldset>
    <div><button type="submit" class="btn primary"${standalone ? " disabled" : ""}>保存确认</button></div>
    <p class="quiet">确认后可提高相应知识点的排程优先级，掌握度仍由测验证据计算。</p></form>` : empty("保存关联知识点后可确认困难。")) : "";
  return heading("学习日志","记录学习内容与自报时长。困难标签经你确认后才影响排程。",action("journal-new","新建日志",{css:"primary"})) +
    `<div class="journal-grid"><aside>${recent}</aside><div class="section-stack">${panel(current ? "编辑日志" : "写学习日志",editor,current?.date || today)}${tags}</div></div>`;
}
function showExportStatus() {
  const surface = $("#exportJobs");
  if (surface) surface.innerHTML = exportJobs();
}
async function watchExport(job) {
  for (let count = 0; count < 32 && ["pending","running"].includes(job.status); count++) {
    await new Promise(resolve => setTimeout(resolve,500));
    if (!controller.exports.has(job.id)) return;
    try {
      job = await api("/exports/" + encodeURIComponent(job.id));
    } catch (error) {
      if (![404,410].includes(error.status)) continue;
      if (controller.exports.has(job.id)) controller.exports.set(job.id,{id:job.id,status:"invalidated"});
      showExportStatus();
      return;
    }
    if (!controller.exports.has(job.id)) return;
    controller.exports.set(job.id,job);
    showExportStatus();
  }
}
function confirmAction(title, description, ok) {
  const dialog = $("#dialog");
  if (dialog.open) return Promise.resolve(false);
  $("#modalTitle").textContent = title;
  $("#modalBody").textContent = description;
  $("#modalOk").textContent = ok;
  dialog.returnValue = "cancel";
  return new Promise(resolve => {
    dialog.addEventListener("close",() => resolve(dialog.returnValue === "confirm"),{once:true});
    dialog.showModal();
  });
}
function handleDeletedLogs(next) {
  const count = next.deleted_count;
  if (count !== 0) controller.exports.clear();
  if (controller.journal && !next.logs.some(item => item.id === controller.journal)) controller.journal = null;
  update(next,count === 0 ? "该区间没有日志。" : "日志已删除，关联困难已撤销。后续排程和当月日志统计将采用更新后的数据。");
}

Object.assign(VIEWS,{journal:journalView});
Object.assign(ACTIONS,{
  "journal-select":(button,id) => { controller.journal = id; render(); $("#journalText").focus(); },
  "journal-new":() => { controller.journal = null; render(); $("#journalText").focus(); },
  "journal-delete":(button,id) => perform(button,async () => handleDeletedLogs(await api("/journals/" + encodeURIComponent(id),"DELETE"))),
  export:button => perform(button,async () => {
    const job = await api("/exports","POST",{});
    controller.exports.set(job.id,job);
    showExportStatus();
    setMessage("已申请导出。");
    void watchExport(job);
  }),
  consent:button => perform(button,() => write("/account/consent","PATCH",{enabled:!controller.state.account.ai_consent},"模型授权已更新。")),
  "request-delete":async button => {
    if (!await confirmAction("申请注销账户","确认后进入 7 天冷静期，可在此期间取消。到期后会清理账户和个人数据。","确认申请")) return;
    await perform(button,() => write("/account/deletion","POST",{},"已申请注销，可在冷静期内取消。"));
  },
  "cancel-delete":button => perform(button,() => write("/account/deletion","DELETE",undefined,"已取消注销，账户恢复为正常状态。"))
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
  "delete-range":async form => {
    if (form.get("start") > form.get("end")) throw new Error("结束日期必须不早于起始日期。");
    const query = new URLSearchParams({start:form.get("start"),end:form.get("end")});
    handleDeletedLogs(await api("/journals?" + query,"DELETE"));
  }
});
function openLinkedQuiz(id,mode,{taskId = null,review = false} = {}) {
  controller.quizMode = mode;
  controller.quizTopic = id;
  controller.quizTask = taskId;
  controller.quizReview = review;
  controller.attempt = null;
  controller.result = null;
  go("quiz");
}
function availableQuizTopics() {
  const {goal,quiz_topics} = controller.state;
  return controller.quizMode === "stage" ? quiz_topics.filter(id => goal?.scope?.includes(id)) : quiz_topics;
}
function quizView() {
  const {attempt,result,quizMode,quizTask,quizReview} = controller;
  const modes = `<div class="quiz-cards" aria-label="测验类型">${Object.entries(MODES).map(([mode,[name,desc]]) => `<button type="button" class="quiz-card ${mode === quizMode ? "is-selected" : ""}" aria-pressed="${mode === quizMode}" data-action="quiz-mode" data-value="${mode}"><h2 class="panel-title">${h(name)}</h2><p>${h(desc)}</p></button>`).join("")}</div>`;
  const ids = availableQuizTopics();
  const todayTopics = tasksFor(controller.state.today).filter(t => ["quiz","review","stage"].includes(t.type)).map(taskTopic);
  const choice = ids.includes(controller.quizTopic) ? controller.quizTopic : ids.find(id => todayTopics.includes(id)) || ids[0];
  const linked = quizTask ? controller.state.tasks.find(task => task.id === quizTask) : null;
  const context = linked || quizReview ? `<div><p class="semibold">${h(controller.quizTopic)} · ${h(topicName(controller.quizTopic))}</p><p class="quiet">${linked ? "关联计划任务 · " + h(TYPES[linked.type] || linked.type) : "关联到期复习提醒"}</p><input type="hidden" name="topic" value="${h(controller.quizTopic)}"></div>` : "";
  const selector = `<div class="field"><label for="quizTopic">选择本批知识点</label><select id="quizTopic" name="topic" required>${ids.map(id => `<option value="${h(id)}"${choice === id ? " selected" : ""}>${h(id)} ${h(topicName(id))}</option>`).join("")}</select></div>`;
  const controls = context || (ids.length ? selector : "");
  const select = controls ? `<form class="form" data-form="issue-quiz">${controls}
    <div><button class="btn primary" type="submit"${standalone ? " disabled" : ""}>开始测验</button></div></form>` : empty("当前模式没有已覆盖的知识点。请设置阶段范围，或选择其他模式。");
  const scope = panel("测验范围",select + body('<p class="quiet">固定题库覆盖 K01–K10，每个知识点 3 题。用计划任务或到期提醒进入测验，系统可核对学习与复习的关联记录。</p>'));
  let active = modes + scope;
  if (attempt && !result) {
    const questions = attempt.questions.map((q,index) => `<fieldset class="fieldset q-item"><legend class="q-stem">${index + 1}. ${h(q.text)}</legend><div class="opts">${q.options.map((option,i) => `<label class="opt"><input required type="radio" name="${h(q.id)}" value="${i}"><span>${h(option)}</span></label>`).join("")}</div></fieldset>`).join("");
    const confidence = `<div class="field confidence-field"><label for="quizConfidence">提交前，你对这次答案有多大把握？（可选）</label><select id="quizConfidence" name="confidence"><option value="">暂不填写</option>${Object.entries(CONFIDENCE_LABELS).map(([id,label]) => `<option value="${id}">${h(label)}</option>`).join("")}</select></div>`;
    active = panel(topicName(attempt.topic_id) + " · " + MODES[quizMode][0],`<form class="form quiz-body" data-form="submit-quiz">${questions}${confidence}<div><button class="btn primary" type="submit">提交作答</button></div></form>`,attempt.expires_at ? "截止 " + formatTime(attempt.expires_at) : "3 题");
  } else if (attempt && result) {
    const node = topic(attempt.topic_id);
    const rows = attempt.questions.map((q,i) => {
      const score = result.results.find(row => row.id === q.id);
      return `<tr><td>${i + 1}. ${h(q.text)}</td><td>${h(q.options[score.selected])}</td><td>${h(q.options[score.correct_option])}</td><td>${score.correct ? "正确" : "错误"}</td></tr>`;
    }).join("");
    const table = `<div class="table-wrap"><table><thead><tr><th scope="col">题目</th><th scope="col">你的选择</th><th scope="col">正确答案</th><th scope="col">判定</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    const signal = result.measurement ? `<div class="row"><p class="quiet">月报分类 ${tag(MEASUREMENT_LABELS[result.measurement] || "练习表现",result.measurement === "delayed" ? "pine" : "")}</p>${result.confidence ? `<p class="quiet">作答前信心 · ${h(CONFIDENCE_LABELS[result.confidence])}</p>` : ""}</div>` : "";
    active = panel("测验结果",body(`<div class="row"><p class="result-score num">${h(result.correct)} / ${h(result.total)}</p>${topicBadges(node)}</div>${signal}${table}<div class="form-actions">${action("node","查看证据轨迹",{value:node.id})}${link("report","查看月报")}</div>`));
  }
  const exit = attempt ? action("quiz-reset",result ? "返回测验选择" : "退出本次测验") : "";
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
    <fieldset class="field fieldset"><legend>阶段知识点</legend>${fieldCheck("scope",topics.map(row => row.id),goal?.scope)}</fieldset>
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
  "quiz-mode":(button,mode) => { controller.quizMode = mode; controller.quizTask = null; controller.quizReview = false; render(); },
  "quiz-reset":() => { controller.attempt = null; controller.result = null; controller.quizTask = null; controller.quizReview = false; render(); },
  "topic-quiz":(button,id) => openLinkedQuiz(id,"self"),
  "due-quiz":(button,id) => openLinkedQuiz(id,"daily",{review:true}),
  "task-quiz":(button,id) => {
    const task = controller.state.tasks.find(row => row.id === id);
    if (task) openLinkedQuiz(taskTopic(task),task.type === "stage" ? "stage" : "daily",{taskId:id});
  },
  "clear-goal":button => perform(button,() => write("/goals","PUT",{stage:"",final:"",due:null,scope:[]},"学习目标已清除。")),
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
    if (controller.quizTask) data.task_id = controller.quizTask;
    if (controller.quizReview) data.review = true;
    controller.attempt = await api("/quizzes","POST",data);
    controller.result = null;
    render();
  },
  "submit-quiz":async form => {
    const id = controller.attempt.id;
    const answers = Object.fromEntries(controller.attempt.questions
      .filter(question => form.has(question.id)).map(question => [question.id,Number(form.get(question.id))]));
    const confidence = form.get("confidence");
    const data = confidence ? {answers,confidence} : {answers};
    const result = await api(`/quizzes/${encodeURIComponent(id)}/submit`,"POST",data);
    controller.result = result;
    update(result.state,"测验已提交，可查看结果和证据。");
  },
  goal:form => {
    const goal = {stage:form.get("stage").trim(),final:form.get("final").trim(),due:form.get("due"),scope:form.getAll("scope")};
    if (!goal.stage || !goal.final || !goal.scope.length) throw new Error("请填写两个目标，并至少选择一个阶段知识点。");
    return write("/goals","PUT",goal,"目标已保存，可进入排程预览。");
  },
  weekly:form => {
    const weekly = Object.fromEntries(DAYS.map((_,index) => [index+1,parseSlots(form.get(String(index+1)))]));
    return write("/availability","PUT",{weekly,exceptions:controller.state.availability.exceptions},"每周可用时间已保存。");
  },
  exception:form => {
    const next = structuredClone(controller.state.availability);
    next.exceptions[form.get("date")] = parseSlots(form.get("slots"));
    return write("/availability","PUT",next,"日期例外已保存。");
  }
});
