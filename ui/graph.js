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
function openNode(id, trigger) {
  const node = topic(id);
  if (!node) return;
  controller.selectedNode = id;
  controller.nodeTrigger = trigger;
  $$(".node").forEach(button => button.classList.toggle("selected",button.dataset.value===id));
  $$(".edge").forEach(edge => edge.classList.toggle("highlight",edge.dataset.from === id || edge.dataset.to === id));
  $("#drTitle").textContent = node.id + " · " + node.name;
  const prereqs = node.prerequisites.map(id => action("node",topicName(id),{value:id,css:"sm"})).join(" ");
  const review = reviewInfo(node);
  const next = review.next_review_at ? formatDate(review.next_review_at,{year:"numeric",month:"long",day:"numeric"}) : null;
  const evidence = node.formal_evidence;
  const summary = node.score == null ? "暂无有效测验证据" : `窗口分数 ${node.score}% · ${node.days} 个证据日 · ${evidence ? `${evidence.correct} / ${evidence.questions} 题` : `${node.questions} 题`}`;
  const sampleNote = node.evidence_timeline?.some(event => event.source === "sample") || standalone && node.evidence?.length ?
    '<p class="quiet">图谱初始投影含演示记录，月报使用实际作答单独计算。</p>' : "";
  const canQuiz = controller.state.quiz_topics.includes(id);
  const quizAction = review.state === "due" ?
    action("due-quiz","进行到期复习测验",{value:id,css:"primary",write:true}) :
    action("topic-quiz","自测本知识点",{value:id,css:"primary",write:true});
  $("#drawerBody").innerHTML = `<div class="d-sec"><p class="d-label">${h(node.group)}</p><p class="d-text">${h(node.description)}</p></div>
    <dl class="node-status-pair"><div><dt>掌握度</dt><dd>${badge(masteryState(node))}</dd></div><div><dt>复习安排</dt><dd>${reviewBadge(review.state)}${next ? `<small>${h(next)}</small>` : ""}</dd></div></dl>
    <div class="d-sec"><h2 class="d-label">前置知识</h2>${prereqs || "无"}</div>
    <div class="d-sec"><h2 class="d-label">证据轨迹</h2><p class="d-text">${h(summary)}</p>${sampleNote}${nodeTimeline(node)}</div>
    <div class="d-sec"><h2 class="d-label">预审资源</h2>${resourceLinks([id])}</div>
    ${canQuiz ? quizAction : ""}`;
  const drawer = $("#drawer");
  drawer.hidden = false;
  drawer.classList.add("open");
  $("#drawerClose").focus();
}
function nodeTimeline(node) {
  const timeline = node.evidence_timeline || (node.evidence || []).map(item => ({...item,kind:"quiz",source:"sample"}));
  const live = timeline.filter(event => event.source !== "sample");
  const examples = timeline.filter(event => event.source === "sample");
  const list = events => `<ol class="node-timeline">${[...events].reverse().map(event => {
    const type = event.kind === "quiz" ? (MEASUREMENT_LABELS[event.measurement] || "测验") :
      event.kind === "learning" ? (event.activity === "review" ? "完成复习任务" : "完成学习任务") : event.status === "revoked" ? "撤销困难标签" : "确认困难";
    const result = Number.isFinite(event.correct) ? ` · ${event.correct} / ${event.total} 题` : "";
    const score = Number.isFinite(event.score) ? `窗口分数 ${event.score}%` : "";
    const state = event.mastery_state && LABELS[event.mastery_state] ? LABELS[event.mastery_state] : "";
    const form = event.form_id ? [event.form_id,event.formal ? "正式证据" : "练习记录"].join(" · ") : "";
    return `<li><time datetime="${h(event.at || event.date)}">${h(formatDate(event.date))}</time><div><strong>${h(type + result)}</strong><small>${h([form,score,state].filter(Boolean).join(" · "))}</small></div></li>`;
  }).join("")}</ol>`;
  return (live.length ? list(live) : '<p class="quiet empty-evidence">暂无本人的观察记录。</p>') +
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
    stage.insertAdjacentHTML("beforeend",`<button type="button" class="node" data-action="node" data-value="${h(node.id)}" data-st="${h(masteryState(node))}" data-review-state="${h(reviewInfo(node).state)}" style="left:${x}px;top:${y}px"><span class="n-title">${h(node.id)} ${h(node.name)}</span><span class="n-meta">${h(LABELS[masteryState(node)])}<span class="node-review" data-review="${h(reviewInfo(node).state)}">${h(reviewInfo(node).state === "due" ? "到期" : reviewInfo(node).state === "scheduled" ? "已安排" : "未安排")}</span></span></button>`);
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
    $$(".node,.gl-item").forEach(element => {
      const searchable = element.textContent + " " + REVIEW_LABELS[element.dataset.reviewState];
      const found = searchable.toLowerCase().includes(search);
      element.classList.toggle("dim",!found);
      if (element.classList.contains("gl-item")) element.hidden = !found;
    });
  };
}
let graphObserver;
