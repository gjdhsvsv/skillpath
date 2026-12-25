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
const PRACTICE_LABELS = {
  range_stop_included:"停止边界",range_start_ignored:"指定起点",range_order_reversed:"倒序步长",
  range_equal_endpoints_one_value:"起止相同的区间",for_iterates_indices:"循环变量取值",
  for_drops_repeated_value:"重复元素遍历",for_repeats_first_value:"指定轮次取值",for_empty_runs_once:"空序列循环"
};

function performanceSummary(row) {
  if (!row?.batches) return "0 个有效批次";
  return `${row.correct} / ${row.questions} 题正确 · ${row.batches} 个批次`;
}
function measuredOutcomes(learning) {
  const outcomes = [
    ["immediate","即时表现","关联学习当天的测验。首次满分还需要跨日复习来确认。"],
    ["delayed","跨日复测","复习到期，距最近一次同主题站内接触已满 24 小时。"],
    ["practice","练习表现","本月自由练习、针对练习和受干扰的测验。"]
  ];
  return `<div class="outcome-grid">${outcomes.map(([key,label,notes]) => {
    const practice = key === "practice";
    const formal = learning?.formal_performance?.[key];
    const fixed = learning?.fixed_performance?.[key];
    const useFormal = formal && (formal.batches || !fixed?.batches);
    const score = practice ? learning?.practice_activity ?? learning?.performance?.practice :
      useFormal ? formal : fixed ?? learning?.performance?.[key];
    const kind = practice ? "" : useFormal ? (key === "delayed" ? "正式换题" : "正式即时") : "固定题";
    const breakdown = !practice && useFormal && fixed?.batches ?
      `<p class="outcome-sample" data-cohort="fixed">固定题 ${h(performanceSummary(fixed))}</p>` : "";
    const noFormal = !practice && formal && !useFormal && !formal.batches ?
      `<p class="quiet">本月暂无${key === "delayed" ? "正式换题" : "正式即时"}记录。</p>` : "";
    return `<section class="panel outcome-card" data-measurement="${key}">
      <h2>${label}</h2><p class="outcome-value num">${h(reportPercent(score?.rate))}</p>
      <p class="outcome-sample" data-cohort="${practice ? "practice" : useFormal ? "formal" : "fixed"}">${kind} ${h(performanceSummary(score))}</p>
      ${breakdown}${noFormal}<p class="quiet">${notes}</p>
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
  const explanation = topic(current.topic_id)?.evidence_kind === "fixed" ?
    "这里显示同题基础测验的窗口分数。自由练习不改变曲线。" : current.formal_batches ? "每点为当日正式掌握度。窗口可包含上月正式记录，练习不改变曲线。" : "每点为当日有效证据更新后的掌握度窗口分数，包含练习记录的实际作答。";
  const rows = current.trend.map(day => `<tr><td>${h(day.date)}</td><td>${h(reportPercent(day.score))}</td><td>${h(day.questions ?? "—")}</td><td>${h(LABELS[day.mastery_state] || "—")}</td></tr>`).join("");
  const last = current.trend.filter(day => Number.isFinite(day.score)).at(-1);
  return body(controls + trendChart(current.trend,learning.period_start,asOf) +
    `<p class="quiet">掌握窗口最后证据日 ${h(last.date)}。${explanation}</p>
    <details class="report-details"><summary>查看逐日数据</summary><table><thead><tr><th scope="col">日期</th><th scope="col">分数</th><th scope="col">窗口题数</th><th scope="col">掌握度</th></tr></thead><tbody>${rows}</tbody></table></details>
    ${action("node","查看知识点证据轨迹",{value:current.topic_id,css:"sm"})}`);
}
function formalBatchDetails(batch, reviewBasis) {
  const metadata = [
    batch.form_id,Number.isFinite(batch.elapsed_hours) ? `间隔 ${Number(batch.elapsed_hours.toFixed(1))} 小时` : "",
    batch.seen_before === true ? "本档案此前发过" : batch.seen_before === false ? "本档案此前未发过，站外接触未知" : "发题历史待核对",
    batch.hinted === true ? "有提示" : batch.hinted === false ? "无站内提示" : "提示记录待核对"
  ].filter(Boolean).join(" · ");
  const rows = batch.items.map(item => {
    const blank = item.error_tag === "no_response" || item.first_response == null ||
      (typeof item.first_response === "string" && !item.first_response.trim());
    const unresolved = item.needs_review || item.error_tag === "unclassified";
    const verdict = blank ? "漏答" : unresolved ? "未得分，待复核" : item.correct ? "正确" : "错误";
    const error = !blank && !unresolved && item.error_tag ? `<span>${h(quizErrorLabel(item.error_tag))}</span>` : "";
    const rubric = item.rubric_version ? "评分版本 " + item.rubric_version : "评分版本未记录";
    return `<li><p><strong>${h(item.id)} · ${h(item.version)}</strong> · ${h(rubric)} · ${verdict}</p>
      ${item.text ? `<p>${h(item.text)}</p>` : ""}
      <p>首答 <code class="quiz-answer">${blank ? "未作答" : h(quizAnswer(item.first_response))}</code> · 标准答案 <code>${h(quizAnswer(item.expected))}</code></p>${error}</li>`;
  }).join("");
  const previous = batch.id === reviewBasis ? (batch.items.some(item => !item.correct && item.error_tag !== "no_response") ?
    "查看上次错题 · " : "核对上次漏答 · ") : "";
  return `<details class="report-details formal-batch" data-batch-id="${h(batch.id)}">
    <summary>${previous || "查看"}${h(MEASUREMENT_LABELS[batch.measurement])}原作答 · ${h(batch.correct)} / ${h(batch.total)} 题 · ${h(batch.date)}${batch.date.startsWith(controller.state.report.month) ? "" : "（跨月）"}</summary>
    <p class="quiet">${h(metadata)} · 提交于 ${h(formatTime(batch.submitted_at))}</p>
    <p class="quiet">批次 <code>${h(batch.id)}</code></p><ul class="plain-list">${rows}</ul></details>`;
}
function formalTopicReport(row) {
  const node = topic(row.topic_id);
  const windowEvidence = node?.formal_evidence;
  const recommendation = row.recommendation;
  const gate = eligibilityFor(row.topic_id);
  const practiceError = recommendation?.kind === "practice_error" ? recommendation.practice_error : null;
  const practice = practiceError ? `<button type="button" class="btn sm" data-action="practice-quiz" data-value="${h(row.topic_id)}" data-practice-error="${h(practiceError)}"${standalone ? " disabled" : ""}>练习${h(PRACTICE_LABELS[practiceError] || "这个错因")}</button>` : "";
  const windowBatches = row.window_batches || node?.evidence || [];
  const batches = new Map();
  for (const batch of [...row.formal_batches,...windowBatches,recommendation?.batch]) {
    if (batch?.items) batches.set(batch.id,batch);
  }
  const evidence = [...batches.values()].sort((a,b) => a.submitted_at.localeCompare(b.submitted_at))
    .map(batch => formalBatchDetails(batch,recommendation?.review_basis)).join("");
  const missing = row.delayed_evidence === "missing" ? (windowEvidence?.questions ? "尚无正式延迟证据。缺测不作零分处理。" : "尚无正式即时记录。") : "";
  const status = missing || gate?.action === "resume" || (gate?.action === "exhausted" && recommendation?.kind !== "consolidate") ?
    `<p class="quiet">${missing}${h(quizGateNote(gate))}</p>` : "";
  const crossMonth = windowBatches.some(batch => !batch.date.startsWith(controller.state.report.month));
  const windowLabel = crossMonth ? '<p class="quiet">掌握度窗口包含跨月记录。上方三项表现只计本月作答。</p>' : "";
  const evidenceWindow = windowEvidence?.questions ? `<p>掌握度 ${h(reportPercent(node.score))} · ${h(windowEvidence.correct)} / ${h(windowEvidence.questions)} 题 · ${badge(masteryState(node))}</p>
    <p class="quiet">掌握窗口最后证据日 ${h(windowBatches[0]?.date || "未记录")}</p>` : "";
  const progress = row.targeted_practice?.batches ?
    `<p class="quiet">复测后已完成对应练习，${h(performanceSummary(row.targeted_practice))}。正式掌握度不变。</p>` : "";
  const freePractice = action("topic-quiz","继续练习",{value:row.topic_id,css:"sm",write:true});
  let next = nextQuizAction(row.topic_id);
  if (gate?.action !== "resume" && practiceError) {
    const hint = practiceError === "for_drops_repeated_value" ? "每轮都要记录，重复值仍需保留。" : "";
    next = `<p>这次复测中有 ${h(recommendation.error_count)} 题出现「${h(quizErrorLabel(practiceError))}」的作答特征。${hint}</p>${progress}${practice}`;
  } else if (gate?.action !== "resume" && recommendation?.kind === "review_answers") {
    const omissions = recommendation.omitted_count ? `本次复测漏答 ${h(recommendation.omitted_count)} 题。请先核对漏答。` : "";
    next = `<p>${omissions}可展开下方原作答逐题核对，暂不能确定具体错因。</p>${freePractice}`;
  } else if (!next && recommendation?.kind === "consolidate") {
    const result = masteryState(node) === "mastered" ? "本次全对，累计已达标。" :
      `${recommendation.review_basis ? "比上次有进步。" : ""}本次全对，累计仍缺达标证据。`;
    const exhausted = gate?.action === "exhausted" ? "暂无新题。" : "";
    next = `<p>${result}${exhausted}自由练习不改变正式掌握度。</p>${freePractice}`;
  } else if (!next) {
    if (gate?.action === "study") next = link("home","查看今日学习","sm");
    else if (gate?.action === "blocked") next = link("plan","查看计划","sm");
    else if (gate?.action === "exhausted") next = freePractice;
  }
  return `<section class="block-row formal-topic"><h3>${h(row.topic_id)} · ${h(topicName(row.topic_id))}</h3>
    ${evidenceWindow}${windowLabel}${status}${next}${evidence}</section>`;
}
function formalEvidencePanel(topics) {
  const pilotTopics = topics.filter(row => Array.isArray(row.formal_batches))
    .sort((a,b) => Number(Boolean(b.window_batches?.length)) - Number(Boolean(a.window_batches?.length)));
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
  return panel("保持率与遗忘风险",body(`<details class="report-details">
    <summary>探索估计，尚未校准，不作为解锁依据</summary>${content}${missing}
    <p class="quiet">按有效延迟复习记录拟合指数衰减模型。固定题可能带来熟悉效应。</p></details>`),label);
}
function conceptPanel(topics) {
  const rows = topics.flatMap(row => row.concept_errors.filter(item => item.errors || item.omitted).map(item => ({...item,topicId:row.topic_id})));
  rows.sort((first,second) => second.errors - first.errors);
  const list = rows.map(row => {
    const signals = row.signals?.length ? `<ul class="concept-signals">${row.signals.map(signal => `<li>${h(signal.label)} · ${h(signal.count)} 次</li>`).join("")}</ul>` : "";
    const unresolved = row.needs_review ? `<p class="quiet">其中 ${h(row.needs_review)} 题待复核</p>` : "";
    return `<tr><td><button type="button" class="linklike" data-action="node" data-value="${h(row.topicId)}">${h(topicName(row.topicId))}</button></td><td>${h(row.label)}${signals}</td>
      <td>实答 ${h(row.attempts)} · 答错 ${h(row.errors)} · 漏答 ${h(row.omitted ?? 0)}${unresolved}</td></tr>`;
  }).join("");
  return panel("错题与漏答",list ? body('<p class="quiet">已交卷的漏答计入测验总题数，单列在漏答栏。答错只统计实际作答，错因仅展示匹配到的作答特征。</p>' +
    `<div class="table-wrap"><table><thead><tr><th scope="col">知识点</th><th scope="col">概念</th><th scope="col">本月作答</th></tr></thead><tbody>${list}</tbody></table></div>`) :
    empty("暂无带概念标签的错题或漏答。"));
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
  const observedTopics = report.observed_topics_count ?? controller.state.topics.filter(row => row.evidence_timeline?.some(event =>
    event.kind === "quiz" && event.source === "observed" && event.date.startsWith(report.month))).length;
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
function coachSkillPanel(report) {
  const rows = (report.skills || []).filter(row => row.attempts);
  if (!report.coach) return "";
  if (!rows.length) return panel("子技能掌握（未校准）", empty("完成一次教练模式测验后，这里会显示子技能的概率掌握度、复习时间与预测回忆。"));
  const list = rows.sort((a,b) => a.p - b.p).map(row => `<tr>
    <td>${h(row.id)} · ${h(row.name)}</td>
    <td>${h(Math.round((row.p || 0) * 100))}%</td>
    <td>${badge(row.state)}</td>
    <td>${h(row.scaffold || "—")}</td>
    <td>${row.next_review_at ? h(String(row.next_review_at).slice(0,10)) : "—"}</td>
    <td>${row.predicted_recall != null ? h(Math.round(row.predicted_recall * 100)) + "%" : "—"}</td>
    <td>${h(row.last_error_tag ? quizErrorLabel(row.last_error_tag) : "—")}</td></tr>`).join("");
  const note = report.uncalibrated ? '<p class="quiet">BKT 掌握概率与 FSRS-lite 复习时间为未校准的工程默认值，仅作展示，不作为解锁依据。</p>' : "";
  return panel("子技能掌握与预测回忆", body(note + `<div class="table-wrap"><table><thead><tr>
    <th scope="col">子技能</th><th scope="col">掌握概率</th><th scope="col">状态</th><th scope="col">脚手架</th>
    <th scope="col">下次复习</th><th scope="col">预测回忆</th><th scope="col">最近错因</th></tr></thead><tbody>${list}</tbody></table></div>`),
    `${rows.length} 项 · 未校准`);
}
function coachRemediationPanel(report) {
  if (!report.coach) return "";
  const rows = report.remediations || [];
  if (!rows.length) return panel("错因矫正进度", empty("正式测验出错后会在这里显示矫正进度。"));
  const labels = {open:"进行中",resolved:"已解决",escalated:"建议人工介入"};
  const list = rows.map(row => `<li class="block-row"><p class="semibold">${h(row.skill_id)} · ${h(quizErrorLabel(row.error_tag))} ${tag(labels[row.status] || row.status, row.status === "resolved" ? "pine" : row.status === "escalated" ? "amber" : "")}</p>
    <p class="quiet">第 ${h(row.round)} / ${h(row.max_rounds)} 轮 · 开始 ${h(formatTime(row.opened_at))}${row.resolved_at ? ` · 解决 ${h(formatTime(row.resolved_at))}` : ""}</p>
    <p class="quiet">${h(row.explanation || "")}</p></li>`).join("");
  return panel("错因矫正进度", `<ul class="plain-list">${list}</ul>`, `${rows.filter(row => row.status === "open").length} 项进行中`);
}
function reportView() {
  const {report,logs} = controller.state;
  const {learning} = report;
  const [year,month] = report.month.split("-");
  const title = heading(`${year} 年 ${Number(month)} 月学习报告`,"分别看本月的即时表现、跨日复测和练习，再查看原答与下一步。",link("quiz","去测验"),`截至 ${report.as_of} · 当月进行中`);
  const scope = learning ? `<p class="quiet report-scope">覆盖 K01–K10（${h(learning.bank_coverage ?? 10)} 个知识点）。${h(learning.bank_note || "")}${learning.formal_performance ? " 试点复测用于核对学习表现，尚未验证预测能力。" : ""}</p>` :
    '<p class="quiet report-scope">本地界面预览使用样例日程。启动服务后可查看实际作答产生的学习成效。</p>';
  const analysis = learning ?
    `<div class="report-grid learning-report-grid"><div class="section-stack">
      ${formalEvidencePanel(learning.topics)}${coachRemediationPanel(report)}${coachSkillPanel(report)}${panel("知识点分数趋势",`<div id="trendContent">${selectedTrend(learning,report.as_of)}</div>`)}
      ${conceptPanel(learning.topics)}${selfReportPanel(learning.topics)}
      </div><aside>${retentionPanel(learning)}</aside></div>` : "";
  return title + `<div class="section-stack">${measuredOutcomes(learning)}${scope}${analysis}${reportParticipation(report,logs,learning)}${archivedReportPanel(controller.state.report_history)}</div>`;
}
