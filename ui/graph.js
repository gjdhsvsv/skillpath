function pathView() {
  const state = controller.state;
  return heading("学习路径","按前置依赖查看 24 个知识点。节点同时显示掌握度和复习安排，详情可查看证据轨迹。") +
    `<div class="graph-wrap">
      <div class="graph-bar"><label class="search"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 5 5"/></svg><input id="graphSearch" type="search" placeholder="搜索知识点或状态" aria-label="搜索知识点或状态"></label>
      <div class="legend labeled-legend" aria-label="两类状态"><span><strong>掌握度</strong> ${Object.keys(LABELS).map(badge).join("")}</span><span><strong>复习安排</strong> ${Object.keys(REVIEW_LABELS).map(reviewBadge).join("")}</span></div>
      <div class="zoom-grp"><button class="btn" type="button" id="zoomOut" aria-label="缩小">−</button><button class="btn" type="button" id="zoomIn" aria-label="放大">+</button><button class="btn" type="button" id="zoomReset">适应窗口</button></div></div>
      <p class="graph-key">箭头指向依赖节点。节点底色对应掌握度，右侧标签对应复习安排。</p>
      <div class="canvas" id="canvas"><div class="stage" id="stage">
        <svg class="edges" id="edges" aria-hidden="true"></svg>
      </div><p class="graph-tip">拖动画布移动 · 使用按钮或 Ctrl + 滚轮缩放</p></div>
      <div class="graph-list">${state.topics.map(node => `<button class="gl-item" type="button" data-action="node" data-value="${h(node.id)}" data-st="${h(masteryState(node))}" data-review-state="${h(reviewInfo(node).state)}"><strong>${h(node.id)}</strong><span>${h(node.name)}</span><span class="gl-st">${topicBadges(node)}</span></button>`).join("")}</div>
    </div>`;
}
function coachSkillsSection(node) {
  if (controller.state.profile_mode !== "coach" || !Array.isArray(node.skills) || !node.skills.length) return "";
  const rows = node.skills.map(skill => {
    const pct = Math.round((skill.p || 0) * 100);
    const due = skill.next_review_at ? String(skill.next_review_at).slice(0,10) : "—";
    const recall = skill.predicted_recall != null ? Math.round(skill.predicted_recall * 100) + "%" : "—";
    return `<li class="block-row"><p class="semibold">${h(skill.id)} · ${h(skill.name)}</p>
      <p class="quiet">掌握概率 ${h(pct)}% · ${h(LABELS[skill.state] || skill.state)} · 脚手架 ${h(skill.scaffold || "—")} · 下次复习 ${h(due)} · 预测回忆 ${h(recall)}</p></li>`;
  }).join("");
  return `<div class="d-sec"><h2 class="d-label">子技能（未校准）</h2><ul class="plain-list">${rows}</ul></div>`;
}
function openNode(id, trigger) {
  const node = topic(id);
  if (!node) return;
  const paged = !standalone && (!node.evidence_timeline || node.evidence_timeline.length > 20);
  const history = {id,events:[],offset:0,snapshot:null};
  controller.nodeHistory = history;
  controller.selectedNode = id;
  controller.nodeTrigger = trigger;
  $$(".node").forEach(button => button.classList.toggle("selected",button.dataset.value===id));
  $$(".edge").forEach(edge => edge.classList.toggle("highlight",edge.dataset.from === id || edge.dataset.to === id));
  $("#drTitle").textContent = node.id + " · " + node.name;
  const prereqs = node.prerequisites.map(id => action("node",topicName(id),{value:id,css:"sm"})).join(" ");
  const review = reviewInfo(node);
  const next = review.next_review_at ? formatDate(review.next_review_at,{year:"numeric",month:"long",day:"numeric"}) : null;
  const evidence = node.formal_evidence || node.foundation_evidence;
  const summary = node.score == null ? (node.evidence_kind === "fixed" ? "待补测。仅凭练习无法判断是否达标，请先完成关联学习和即时测验。" : "暂无有效测验证据") : `窗口分数 ${node.score}% · ${node.days} 个证据日 · ${evidence ? `${evidence.correct} / ${evidence.questions} 题` : `${node.questions} 题`}`;
  const canQuiz = controller.state.quiz_topics.includes(id);
  const gate = eligibilityFor(id);
  const selfQuiz = action("topic-quiz","自测本知识点",{value:id,css:gate ? "sm" : "primary",write:true});
  const quizAction = gate ? `<p class="quiet">${h(quizGateNote(gate))}</p><div class="form-actions">
    ${nextQuizAction(id,"primary") || (gate.action === "study" ? link("home","查看今日学习") : link("plan","查看计划"))}
    ${selfQuiz}</div>` : review.state === "due" ?
    action("due-quiz","进行到期复习测验",{value:id,css:"primary",write:true}) : selfQuiz;
  $("#drawerBody").innerHTML = `<div class="d-sec"><p class="d-label">${h(node.group)}</p><p class="d-text">${h(node.description)}</p></div>
    <dl class="node-status-pair"><div><dt>掌握度</dt><dd>${nodeBadge(node)}</dd></div><div><dt>复习安排</dt><dd>${reviewBadge(review.state,node.id)}${next ? `<small>${h(next)}</small>` : ""}</dd></div></dl>
    ${coachSkillsSection(node)}
    <div class="d-sec"><h2 class="d-label">前置知识</h2>${prereqs || "无"}</div>
    <div class="d-sec"><h2 class="d-label">证据轨迹</h2><p class="d-text">${h(summary)}</p>
      ${coverageNote(id) ? `<p class="quiet">${h(coverageNote(id))}</p>` : ""}
      ${node.evidence_kind === "fixed" ? '<p class="quiet">固定题只反映同题表现。自由练习不解锁后续课程。</p>' : ""}
      ${node.days === 1 && evidence ? '<p class="quiet">目前只有一个证据日。首次满分也需要在另一天复习，才能判断掌握情况。</p>' : ""}
      <div id="nodeHistory" aria-live="polite">${paged ? '<p class="quiet">正在读取证据…</p>' : nodeTimeline(node)}</div></div>
    <div class="d-sec"><h2 class="d-label">预审资源</h2>${resourceLinks([id])}</div>
    ${canQuiz ? quizAction : ""}`;
  const drawer = $("#drawer");
  drawer.hidden = false;
  drawer.classList.add("open");
  $("#drawerClose").focus();
  if (paged) void loadNodeHistory(history);
}
async function loadNodeHistory(history) {
  const surface = $("#nodeHistory");
  const current = () => controller.nodeHistory === history && surface?.isConnected && !$("#drawer").hidden && !reloadingSession;
  if (!current() || history.loading || history.offset == null) return;
  history.loading = true;
  const previous = $("button",surface);
  if (previous) previous.disabled = true;
  const path = `/topics/${encodeURIComponent(history.id)}/history?limit=20`;
  let refreshed = false;
  try {
    let page;
    try {
      const token = history.snapshot ? `&offset=${history.offset}&snapshot=${encodeURIComponent(history.snapshot)}` : "";
      page = await api(path + token);
    } catch (error) {
      if (!current() || error.status !== 409 || !history.snapshot) throw error;
      history.events = [];
      history.offset = 0;
      history.snapshot = null;
      refreshed = true;
      page = await api(path);
    }
    if (!current() || page.topic_id !== history.id) return;
    history.events.push(...page.items);
    history.snapshot = page.snapshot;
    history.offset = page.next_offset;
    const notice = refreshed ? '<p class="quiet">记录已更新，已重新读取第一页。</p>' : "";
    const pageButton = history.offset == null ? "" : action("history-more",`查看更多（${history.events.length} / ${page.total}）`,{css:"sm"});
    const expanded = $(".sample-evidence",surface)?.open;
    surface.innerHTML = notice + nodeTimeline({evidence_timeline:[...history.events].reverse()}) + pageButton;
    if (expanded && $(".sample-evidence",surface)) $(".sample-evidence",surface).open = true;
  } catch {
    if (!current()) return;
    surface.innerHTML = (history.events.length ? nodeTimeline({evidence_timeline:[...history.events].reverse()}) : "") +
      '<p class="quiet">读取证据失败。</p>' + action("history-more","重试",{css:"sm"});
  } finally { history.loading = false; }
}
function nodeTimeline(node) {
  const timeline = node.evidence_timeline || (node.evidence || []).map(item => ({...item,kind:"quiz",source:"sample"}));
  const live = timeline.filter(event => event.source !== "sample");
  const examples = timeline.filter(event => event.source === "sample");
  const list = events => `<ol class="node-timeline">${[...events].reverse().map(event => {
    const type = event.kind === "quiz" ? (MEASUREMENT_LABELS[event.measurement] || "测验") :
      event.kind === "learning" ? (event.restudy ? "重新学习并确认" : event.activity === "review" ? "完成复习任务" : "完成学习任务") :
        event.status === "revoked" ? "撤销困难标签" : "确认困难";
    const result = Number.isFinite(event.correct) ? ` · ${event.correct} / ${event.total} 题` : "";
    const score = Number.isFinite(event.score) ? `窗口分数 ${event.score}%` : "";
    const state = event.mastery_state && LABELS[event.mastery_state] ? LABELS[event.mastery_state] : "";
    const form = event.form_id ? [event.form_id,event.formal ? "正式证据" : "练习记录"].join(" · ") : "";
    return `<li><time datetime="${h(event.at || event.date)}">${h(formatDate(event.date))}</time><div><strong>${h(type + result)}</strong><small>${h([form,score,state].filter(Boolean).join(" · "))}</small></div></li>`;
  }).join("")}</ol>`;
  const sampleNote = examples.length ? '<p class="quiet">演示记录只供参考，月度学习表现按实际作答计算。</p>' : "";
  return sampleNote + (live.length ? list(live) : '<p class="quiet empty-evidence">暂无本人的观察记录。</p>') +
    (examples.length ? `<details class="sample-evidence"><summary>查看演示记录（${examples.length} 条）</summary><p class="quiet">这些记录用于展示初始界面。</p>${list(examples)}</details>` : "");
}
function mountGraph() {
  const {topics} = controller.state;
  const stage = $("#stage");
  const edges = $("#edges");
  const canvas = $("#canvas");
  const levels = new Map();
  const columns = [];
  topics.forEach(node => {
    const depth = node.prerequisites.length ? Math.max(...node.prerequisites.map(id => levels.get(id) || 0)) + 1 : 0;
    levels.set(node.id,depth);
    (columns[depth] ??= []).push(node);
  });
  const maxRows = Math.max(...columns.map(nodes => nodes.length));
  const width = columns.length * 155 - 30;
  const height = maxRows * 67 - 16;
  const coordinates = new Map();
  const svg = "http://www.w3.org/2000/svg";
  edges.setAttribute("width",width);
  edges.setAttribute("height",height);
  edges.innerHTML = '<defs><marker id="arrow" markerWidth="7" markerHeight="6" refX="6" refY="3" orient="auto"><path d="M0 0L7 3L0 6Z" fill="#849287"/></marker></defs>';
  columns.forEach((nodes,col) => nodes.forEach((node,row) => {
    const x = col * 155;
    const y = 67 * (row + (maxRows - nodes.length) / 2);
    coordinates.set(node.id,{x,y});
    stage.insertAdjacentHTML("beforeend",`<button type="button" class="node" data-action="node" data-value="${h(node.id)}" data-st="${h(masteryState(node))}" data-review-state="${h(reviewInfo(node).state)}" style="left:${x}px;top:${y}px"><span class="n-title">${h(node.id)} ${h(node.name)}</span><span class="n-meta">${h(masteryLabel(node))}<span class="node-review" data-review="${h(reviewInfo(node).state)}">${h(reviewInfo(node).state === "due" ? "到期" : reviewInfo(node).state === "scheduled" ? "已安排" : "未安排")}</span></span></button>`);
  }));
  topics.forEach(node => node.prerequisites.forEach(id => {
    const start = coordinates.get(id);
    const end = coordinates.get(node.id);
    const x1 = start.x + 119, y1 = start.y + 24;
    const x2 = end.x - 3, y2 = end.y + 24;
    const middle = (x1+x2)/2;
    const edge = document.createElementNS(svg,"path");
    edge.setAttribute("d",`M${x1},${y1} C${middle},${y1} ${middle},${y2} ${x2},${y2}`);
    edge.setAttribute("class","edge");
    edge.setAttribute("marker-end","url(#arrow)");
    edge.dataset.from = id;
    edge.dataset.to = node.id;
    edges.append(edge);
  }));
  let scale = 1, x = 0, y = 0, drag = null;
  const paint = () => { stage.style.transform = `translate(${x}px,${y}px) scale(${scale})`; };
  function fit() {
    if (!canvas.clientWidth) return;
    scale = Math.min((canvas.clientWidth-44)/width, (canvas.clientHeight-58)/height, 1.4);
    x = (canvas.clientWidth-width*scale)/2;
    y = (canvas.clientHeight-height*scale)/2;
    paint();
  }
  function zoom(factor, left = canvas.clientWidth/2, top = canvas.clientHeight/2) {
    const next = Math.min(2,Math.max(.48,scale*factor));
    x = left - (left-x)*next/scale;
    y = top - (top-y)*next/scale;
    scale = next;
    paint();
  }
  fit();
  graphObserver?.disconnect();
  graphObserver = new ResizeObserver(fit);
  graphObserver.observe(canvas);
  $("#zoomOut").onclick = () => zoom(.85);
  $("#zoomIn").onclick = () => zoom(1.18);
  $("#zoomReset").onclick = fit;
  canvas.addEventListener("wheel", event => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    const rect = canvas.getBoundingClientRect();
    zoom(event.deltaY > 0 ? .9 : 1.12,event.clientX-rect.left,event.clientY-rect.top);
  },{passive:false});
  canvas.onpointerdown = event => {
    if (event.button !== 0 || event.target.closest("button")) return;
    drag = {left:event.clientX-x,top:event.clientY-y};
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add("dragging");
  };
  canvas.onpointermove = event => {
    if (!drag) return;
    x = event.clientX-drag.left;
    y = event.clientY-drag.top;
    paint();
  };
  canvas.onlostpointercapture = () => {
    drag = null;
    canvas.classList.remove("dragging");
  };
  $("#graphSearch").oninput = event => {
    const search = event.target.value.trim().toLowerCase();
    let first = null;
    $$(".node,.gl-item").forEach(element => {
      const searchable = element.textContent + " " + REVIEW_LABELS[element.dataset.reviewState];
      const found = searchable.toLowerCase().includes(search);
      element.classList.toggle("dim",!found);
      if (found && !first && element.classList.contains("node")) first = element;
      if (element.classList.contains("gl-item")) element.hidden = !found;
    });
    if (!search) fit();
    else if (first && canvas.clientWidth) {
      scale = Math.max(1,scale);
      x = canvas.clientWidth/2 - (first.offsetLeft + first.offsetWidth/2)*scale;
      y = canvas.clientHeight/2 - (first.offsetTop + first.offsetHeight/2)*scale;
      paint();
    }
  };
}
let graphObserver;
