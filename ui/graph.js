function pathView() {
  const state = controller.state;
  return heading("学习路径","按前置依赖查看 24 个知识点。打开任意节点可查看测验证据与预审资源。") +
    `<div class="graph-wrap">
      <div class="graph-bar"><label class="search"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 5 5"/></svg><input id="graphSearch" type="search" placeholder="搜索知识点或状态" aria-label="搜索知识点或状态"></label>
      <div class="legend" aria-label="五种知识状态">${Object.keys(LABELS).map(badge).join("")}</div>
      <div class="zoom-grp"><button class="btn" type="button" id="zoomOut" aria-label="缩小">−</button><button class="btn" type="button" id="zoomIn" aria-label="放大">+</button><button class="btn" type="button" id="zoomReset">适应窗口</button></div></div>
      <p class="graph-key">箭头指向依赖该前置知识的节点。五种状态以文字和颜色标示。</p>
      <div class="canvas" id="canvas"><div class="stage" id="stage">
        <svg class="edges" id="edges" aria-hidden="true"></svg>
      </div><p class="graph-tip">拖动画布移动 · 使用按钮或 Ctrl + 滚轮缩放</p></div>
      <div class="graph-list">${state.topics.map(node => `<button class="gl-item" type="button" data-action="node" data-value="${h(node.id)}" data-st="${h(node.state)}"><strong>${h(node.id)}</strong><span>${h(node.name)}</span><span class="gl-st">${badge(node.state)}</span></button>`).join("")}</div>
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
  const evidence = node.evidence || [];
  const prereqs = node.prerequisites.map(id => action("node",topicName(id),{value:id,css:"sm"})).join(" ");
  const next = node.next_review_at ? (node.next_review_at.length === 10 ? formatDate(node.next_review_at) : formatTime(node.next_review_at)) : "暂无";
  const summary = node.score == null ? "暂无有效测验证据" : `掌握度 ${node.score}% · ${node.days} 个证据日 · ${node.questions} 题`;
  const evidenceTable = evidence.length ? `<table><thead><tr><th scope="col">日期</th><th scope="col">正确题数</th></tr></thead><tbody>${evidence.map(e => `<tr><td>${h(e.date)}</td><td>${h(e.correct)} / ${h(e.total)}</td></tr>`).join("")}</tbody></table>` : "";
  $("#drawerBody").innerHTML = `<div class="d-sec"><p class="d-label">${h(node.group)}</p><div class="d-state">${badge(node.state)}</div><p class="d-text">${h(node.description)}</p></div>
    <div class="d-sec"><h2 class="d-label">前置知识</h2>${prereqs || "无"}</div>
    <div class="d-sec"><h2 class="d-label">证据窗口</h2><p class="d-text">${h(summary)}</p>${evidenceTable}<p class="d-text">下次复习 ${h(next)}</p></div>
    <div class="d-sec"><h2 class="d-label">预审资源</h2>${resourceLinks([id])}</div>
    ${controller.state.quiz_topics.includes(id) ? action("topic-quiz","自测本知识点",{value:id,css:"primary"}) : ""}`;
  const drawer = $("#drawer");
  drawer.hidden = false;
  drawer.classList.add("open");
  $("#drawerClose").focus();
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
    stage.insertAdjacentHTML("beforeend",`<button type="button" class="node" data-action="node" data-value="${h(node.id)}" data-st="${h(node.state)}" style="left:${x}px;top:${y}px"><span class="n-title">${h(node.id)} ${h(node.name)}</span><span class="n-meta">${h(LABELS[node.state])}</span></button>`);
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
      const found = element.textContent.toLowerCase().includes(search);
      element.classList.toggle("dim",!found);
      if (element.classList.contains("gl-item")) element.hidden = !found;
    });
  };
}
let graphObserver;
