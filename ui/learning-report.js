"use strict";

const reportPercent = value => Number.isFinite(value) ? `${Number(value.toFixed(1))}%` : "证据不足";
const QUIZ_ERRORS = {
  range_stop_included:"把停止值算进结果",
  range_start_ignored:"忽略显式起点",
  range_order_reversed:"把倒序写成升序",
  range_equal_endpoints_one_value:"在起止相同时仍列出该值",
  for_iterates_indices:"把列表下标当作循环变量的值",
  for_drops_repeated_value:"漏掉重复的元素",
  for_repeats_first_value:"把第 3 轮的值写成首元素",
  for_empty_runs_once:"认为空序列仍会执行一次",
  no_response:"未作答",
  unclassified:"错因待核对"
};
const quizErrorLabel = error => QUIZ_ERRORS[error] || error;

function performanceSummary(row) {
  if (!row?.batches) return "0 个有效批次";
  return `${row.correct} / ${row.questions} 题正确 · ${row.batches} 个批次`;
}
function measuredOutcomes(performance) {
  const outcomes = [
    ["immediate","即时表现","完成学习后，同日关联测验的正确率。"],
    ["delayed","有效延迟保持","至少间隔 24 小时且符合条件的复习测验正确率。"],
    ["practice","练习表现","自由练习及缺少可核验关联的作答。"]
  ];
  return `<div class="outcome-grid">${outcomes.map(([key,label,notes]) => {
    const score = performance?.[key];
    return `<section class="panel outcome-card" data-measurement="${key}">
      <h2>${label}</h2><p class="outcome-value num">${h(reportPercent(score?.rate))}</p>
      <p class="outcome-sample">${h(performanceSummary(score))}</p><p class="quiet">${notes}</p>
    </section>`;
  }).join("")}</div>`;
}
function trendChart(rows, start, end) {
  const points = rows.filter(point => Number.isFinite(point.score));
  if (!points.length) return empty("完成有效测验后会显示知识点分数轨迹。");
  const first = +dateObject(start), last = +dateObject(end);
  const range = Math.max(last - first,86_400_000);
  const plotX = point => first === last ? 293 : 48 + 492 * Math.max(0,Math.min(1,(+dateObject(point.date) - first) / range));
  const plotY = value => 130 - 115 * Math.max(0,Math.min(1,value / 100));
  const coords = points.map(point => [plotX(point),plotY(point.score)]);
  const grids = [0,50,100].map(value => `<g class="trend-grid"><line x1="48" x2="540" y1="${plotY(value)}" y2="${plotY(value)}"/><text x="42" y="${plotY(value)+4}" text-anchor="end">${value}%</text></g>`).join("");
  const line = coords.length > 1 ? `<polyline class="trend-line" points="${coords.map(pair => pair.join(",")).join(" ")}"/>` : "";
  const dots = coords.map(([x,y],index) => `<circle class="trend-point" cx="${x}" cy="${y}" r="4"><title>${h(points[index].date)} · ${h(reportPercent(points[index].score))}${Number.isFinite(points[index].questions) ? ` · 窗口 ${points[index].questions} 题` : ""}</title></circle>`).join("");
  return `<svg class="learning-trend" viewBox="0 0 554 157" role="img" aria-label="分数轨迹，从 ${h(start)} 到 ${h(end)}，共 ${points.length} 个观测日">
    ${grids}${line}${dots}
    <text x="48" y="150">${h(start.slice(5))}</text>
    ${end !== start ? `<text x="540" y="150" text-anchor="end">${h(end.slice(5))}</text>` : ""}
  </svg>`;
}
function selectedTrend(learning, asOf) {
  const series = learning.topics.filter(row => row.trend.some(day => Number.isFinite(day.score)))
    .sort((first,second) => second.trend.length - first.trend.length);
  const current = series.find(row => row.topic_id === controller.reportTopic) || series[0];
  if (!current) return empty("暂无可绘制的实际测验记录。");
  const controls = `<div class="row"><label for="trendTopic" class="quiet">知识点</label><select id="trendTopic" class="inline-select">${series.map(row => `<option value="${h(row.topic_id)}"${current.topic_id === row.topic_id ? " selected" : ""}>${h(row.topic_id)} · ${h(topicName(row.topic_id))}</option>`).join("")}</select></div>`;
  const explanation = current.formal_batches ? "每点为当日正式证据更新后的掌握度窗口分数。" : "每点为当日有效证据更新后的掌握度窗口分数，包含练习记录的实际作答。";
  const rows = current.trend.map(day => `<tr><td>${h(day.date)}</td><td>${h(reportPercent(day.score))}</td><td>${h(day.questions ?? "—")}</td><td>${h(LABELS[day.mastery_state] || "—")}</td></tr>`).join("");
  return body(controls + trendChart(current.trend,learning.period_start,asOf) +
    `<p class="quiet">${explanation}</p>
    <details class="report-details"><summary>查看逐日数据</summary><table><thead><tr><th scope="col">日期</th><th scope="col">分数</th><th scope="col">窗口题数</th><th scope="col">掌握度</th></tr></thead><tbody>${rows}</tbody></table></details>
    ${action("node","查看知识点证据轨迹",{value:current.topic_id,css:"sm"})}`);
}
function formalBatchDetails(batch,practice) {
  const metadata = [
    batch.form_id,
    batch.seen_before === true ? "已见题" : batch.seen_before === false ? "未见题" : "发题历史待核对",
    batch.hinted === true ? "有提示" : batch.hinted === false ? "无站内提示" : "提示记录待核对"
  ].filter(Boolean).join(" · ");
  const rows = batch.items.map(item => {
    const error = item.error_tag ? `<span>${h(quizErrorLabel(item.error_tag))}</span>` : "";
    return `<li><p><strong>${h(item.id)} · ${h(item.version)}</strong> · ${item.correct ? "正确" : "错误"}</p>
      ${item.text ? `<p>${h(item.text)}</p>` : ""}
      <p>首答 <code class="quiz-answer">${h(quizAnswer(item.first_response))}</code> · 标准答案 <code>${h(quizAnswer(item.expected))}</code></p>${error}</li>`;
  }).join("");
  return `<details class="report-details formal-batch" data-batch-id="${h(batch.id)}">
    <summary>查看${h(MEASUREMENT_LABELS[batch.measurement])}原作答 · ${h(batch.correct)} / ${h(batch.total)} 题</summary>
    <p class="quiet">${h(metadata)} · 提交于 ${h(formatTime(batch.submitted_at))}</p>
    <p class="quiet">批次 <code>${h(batch.id)}</code></p><ul class="plain-list">${rows}</ul>${practice}</details>`;
}
function formalTopicReport(row) {
  const node = topic(row.topic_id);
  const windowEvidence = node?.formal_evidence;
  const recommendation = row.recommendation;
  const practiceError = recommendation?.practice_error;
  const practice = practiceError ? `<button type="button" class="btn sm" data-action="practice-quiz" data-value="${h(row.topic_id)}" data-practice-error="${h(practiceError)}"${standalone ? " disabled" : ""}>练习${practiceError === "range_stop_included" ? "停止边界" : "这个错因"}</button>` : "";
  const batches = recommendation?.batch ? [...row.formal_batches,recommendation.batch] : row.formal_batches;
  const evidence = batches.map(batch => formalBatchDetails(batch,batch.id === recommendation?.basis ? practice : "")).join("");
  const missing = row.delayed_evidence === "missing" ? '<p class="quiet">尚无正式延迟证据。</p>' : "";
  const evidenceWindow = windowEvidence?.questions ? `<p>掌握度 ${h(reportPercent(node.score))} · ${h(windowEvidence.correct)} / ${h(windowEvidence.questions)} 题 · ${badge(masteryState(node))}</p>` : "";
  const next = practiceError ? `<p>下一步练习错因「${h(quizErrorLabel(practiceError))}」。</p>` :
    recommendation?.kind === "start_review" ? action("due-quiz","开始到期复测",{value:row.topic_id,css:"sm",write:true}) :
      ["follow_plan","wait_for_review"].includes(recommendation?.kind) ? link("plan","按计划复习","sm") : "";
  return `<section class="block-row formal-topic"><h3>${h(row.topic_id)} · ${h(topicName(row.topic_id))}</h3>
    ${evidenceWindow}${missing}${next}${evidence}</section>`;
}
function formalEvidencePanel(topics) {
  const pilotTopics = topics.filter(row => Array.isArray(row.formal_batches));
  return pilotTopics.length ? panel("正式测验与下一步",pilotTopics.map(formalTopicReport).join("")) : "";
}
function bindLearningTrend() {
  const picker = $("#trendTopic");
  if (!picker) return;
  picker.onchange = () => {
    controller.reportTopic = picker.value;
    const {report} = controller.state;
    $("#trendContent").innerHTML = selectedTrend(report.learning,report.as_of);
    bindLearningTrend();
    $("#trendTopic")?.focus();
  };
}
function retentionPanel(learning) {
  const ranking = learning.risk_ranking || [];
  const insufficient = learning.topics.filter(row => row.retention?.status === "insufficient" &&
    (row.trend.length || row.retention.eligible_count > 0));
  const rows = ranking.map(row => `<li class="risk-item"><div class="row">
    <button class="linklike semibold" type="button" data-action="node" data-value="${h(row.topic_id)}">${h(topicName(row.topic_id))}</button>
    ${tag("风险 " + reportPercent(row.risk), "amber")}</div>
    <p class="quiet">预测保持率 ${h(reportPercent(row.probability))} · 估计半衰期 ${h(row.half_life_days)} 天 · ${h(row.eligible_count ?? row.basis_ids.length)} 批</p></li>`).join("");
  const missing = insufficient.length ? `<details class="report-details"><summary>查看证据不足的知识点（${insufficient.length} 项）</summary>
    <ul class="plain-list">${insufficient.map(row => `<li><strong>${h(topicName(row.topic_id))}</strong><p>${h(row.retention.reason)}</p></li>`).join("")}</ul></details>` : "";
  const content = rows ? `<ol class="risk-list">${rows}</ol>` : '<p class="report-noestimate">证据不足</p><p class="quiet">收集满足间隔与样本要求的延迟复习结果后，可按估计风险排序。</p>';
  const forecast = learning.predicted_at || ranking[0]?.predicted_at;
  const label = forecast ? "预测至 " + String(forecast).slice(0,10) : `截至时点后 ${h(learning.prediction_horizon_days || 3)} 天`;
  return panel("预测保持率与遗忘风险",body(content + missing + '<p class="quiet">估计采用截至当前的累计有效延迟复习，使用未校准的指数衰减模型。固定题可能带来熟悉效应。</p>'),label);
}
function conceptPanel(topics) {
  const rows = topics.flatMap(row => row.concept_errors.filter(item => item.errors > 0).map(item => ({...item,topicId:row.topic_id})));
  rows.sort((first,second) => second.errors - first.errors);
  const list = rows.map(row => {
    const signals = row.signals?.length ? `<ul class="concept-signals">${row.signals.map(signal => `<li>${h(signal.label)} · ${h(signal.count)} 次</li>`).join("")}</ul>` : "";
    return `<tr><td><button type="button" class="linklike" data-action="node" data-value="${h(row.topicId)}">${h(topicName(row.topicId))}</button></td><td>${h(row.label)}${signals}</td><td>${h(row.errors)} / ${h(row.attempts)}</td></tr>`;
  }).join("");
  return panel("测验错题对应的概念",list ? body('<p class="quiet">按预审题目标签汇总，只有实际作答进入统计。</p>' +
    `<div class="table-wrap"><table><thead><tr><th scope="col">知识点</th><th scope="col">概念</th><th scope="col">答错 / 作答</th></tr></thead><tbody>${list}</tbody></table></div>`) :
    empty("暂无带概念标签的错题。"));
}
function selfReportPanel(topics) {
  const observed = topics.filter(row => row.difficulty?.log_count || row.confidence?.paired_count);
  if (!observed.length) return panel("自报困难与作答信心",empty("暂无已确认的困难或与测验配对的信心记录。"));
  const rows = observed.map(row => {
    const difficulty = row.difficulty?.log_count ? `<p class="quiet">确认困难 ${h(row.difficulty.log_count)} 条 · ${h(performanceSummary(row.difficulty.performance))}</p>` : "";
    const confidence = row.confidence?.paired_count ? `<p class="quiet">自报信心 ${h(row.confidence.paired_count)} 次 · 高信心未达标 ${h(row.confidence.high_on_incorrect)} 次 · 低信心已达标 ${h(row.confidence.low_on_correct)} 次</p>` : "";
    return `<div class="block-row"><button type="button" class="linklike semibold" data-action="node" data-value="${h(row.topic_id)}">${h(topicName(row.topic_id))}</button>${difficulty}${confidence}</div>`;
  }).join("");
  return panel("自报困难与作答信心",rows + body('<p class="quiet">信心在提交前选填，达标按本批至少答对 2 / 3 题计算。自报记录为理解作答背景提供线索。</p>'));
}
function reportParticipation(report,logs,learning) {
  const recordedLogs = logs.filter(item => item.date.startsWith(report.month) && item.source !== "sample" && !item.id.startsWith("sample-"));
  const minutes = recordedLogs.reduce((sum,log) => sum + (log.minutes || 0),0);
  const observedTopics = learning?.topics.filter(row => row.trend.length).length || 0;
  const rate = report.committed ? (report.completed_on_time / report.committed * 100).toFixed(1) + "%" : "—";
  const metrics = [
    ["按时完成率",rate,`${report.completed_on_time} / ${report.committed} 项`],
    ["有作答记录的知识点",observedTopics,"项"],
    ["学习日志",recordedLogs.length,"条"],
    ["自报学习时长",minutes,"分钟"]
  ];
  const stats = `<dl class="report-process-grid">${metrics.map(([label,value,unit]) => `<div><dt>${h(label)}</dt><dd>${h(value)} <small>${h(unit)}</small></dd></div>`).join("")}</dl>`;
  return panel("学习过程参考",stats + body('<p class="quiet">计划完成、作答覆盖与自报时长用于解释学习过程。</p>'));
}
function reportView() {
  const {report,logs} = controller.state;
  const {learning} = report;
  const [year,month] = report.month.split("-");
  const title = heading(`${year} 年 ${Number(month)} 月学习报告`,"先看本月的即时表现和有效延迟保持，再查证据趋势、薄弱概念与预测风险。",link("quiz","去测验"),`截至 ${report.as_of} · 当月进行中`);
  const scope = learning ? `<p class="quiet report-scope">覆盖 K01–K10（${h(learning.bank_coverage ?? 10)} 个知识点）。${h(learning.bank_note || "")}</p>` :
    '<p class="quiet report-scope">本地界面预览使用样例日程。启动服务后可查看实际作答产生的学习成效。</p>';
  const analysis = learning ?
    `<div class="report-grid learning-report-grid"><div class="section-stack">
      ${formalEvidencePanel(learning.topics)}${panel("知识点分数趋势",`<div id="trendContent">${selectedTrend(learning,report.as_of)}</div>`)}
      ${conceptPanel(learning.topics)}${selfReportPanel(learning.topics)}
      </div><aside>${retentionPanel(learning)}</aside></div>` : "";
  return title + `<div class="section-stack">${measuredOutcomes(learning?.performance)}${scope}${analysis}${reportParticipation(report,logs,learning)}${archivedReportPanel(controller.state.report_history)}</div>`;
}
