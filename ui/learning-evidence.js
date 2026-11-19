"use strict";

const evidenceFlow = {
  reports:new Map(), requests:new Set(), errors:new Map(), month:null,
  skillId:null, attempt:null, hint:null, result:null, focusedSkill:null
};
const DIMENSIONS = {independent:"独立作答",retention:"延迟保持",transfer:"情境迁移"};
const SIGNALS = {independent:"独立作答",assisted:"提示后作答",repeated:"重复练习"};
const PROBE_KINDS = {diagnostic:"初次诊断",confirmation:"独立复测",disambiguation:"辨别矛盾证据",retention:"延迟复测",transfer:"陌生情境"};
const PATTERN_STATES = {suspected:"初步线索",corroborated:"反复出现"};
const CHANGE_STATES = {no_comparable_pair:"缺少可比前后测",improved:"可比作答有改善",declined:"可比作答有回落",unchanged:"可比作答结果相同"};

function dateOrTime(value) {
  return value?.length === 10 ? formatDate(value) : formatTime(value);
}
function nextAvailable(probe) {
  if (!probe?.family) return false;
  if (!probe.available_at) return true;
  const time = probe.available_at.length === 10 ? probe.available_at + "T00:00:00+08:00" : probe.available_at;
  return new Date(time) <= new Date();
}
function probeLabel(kind) {
  return PROBE_KINDS[kind] || "定向验证";
}
const currentEvidenceMonth = () => controller.state.report.month;
const selectedEvidenceMonth = () => evidenceFlow.month || currentEvidenceMonth();
const visibleEvidenceMonth = () => controller.route === "report" ? selectedEvidenceMonth() : currentEvidenceMonth();

function learningSkill(id) {
  return evidenceFlow.reports.get(currentEvidenceMonth())?.subskills.find(skill => skill.id === id);
}
function restoreLearningFocus() {
  const focus = evidenceFlow.focusedSkill;
  if (!focus || controller.route !== "report") return;
  const section = $$(".evidence-card").find(card => card.dataset.skill === focus);
  if (!section) return;
  section.focus();
  evidenceFlow.focusedSkill = null;
}
function refreshLearningViews() {
  const report = $("#learningReport");
  if (report) {
    const month = selectedEvidenceMonth();
    const openCards = new Set();
    const openRecords = new Set();
    const highlighted = new Set();
    const focused = document.activeElement.closest(".evidence-record")?.dataset.observation;
    if (report.dataset.month === month) {
      for (const card of $$(".evidence-card",report)) {
        if ($(".evidence-disclosure",card)?.open) openCards.add(card.dataset.skill);
        for (const record of $$(".evidence-record",card)) {
          if ($("details",record)?.open) openRecords.add(record.dataset.observation);
          if (record.classList.contains("is-basis")) highlighted.add(record.dataset.observation);
        }
      }
    }
    report.dataset.month = month;
    report.innerHTML = learningReportContent();
    for (const card of $$(".evidence-card",report)) {
      const disclosure = $(".evidence-disclosure",card);
      if (disclosure && openCards.has(card.dataset.skill)) disclosure.open = true;
      for (const record of $$(".evidence-record",card)) {
        const id = record.dataset.observation;
        const item = $("details",record);
        if (item && openRecords.has(id)) item.open = true;
        if (highlighted.has(id)) record.classList.add("is-basis");
        if (focused === id && disclosure?.open) record.focus({preventScroll:true});
      }
    }
    restoreLearningFocus();
  }
  const probe = $("#learningProbe");
  if (probe && !evidenceFlow.attempt) probe.innerHTML = probeContent();
}
async function loadLearningReport() {
  restoreLearningFocus();
  if (standalone) return;
  const month = visibleEvidenceMonth();
  const previous = evidenceFlow.reports.get(month);
  if (evidenceFlow.requests.has(month)) return;
  evidenceFlow.requests.add(month);
  evidenceFlow.errors.delete(month);
  if (!previous) refreshLearningViews();
  try {
    const query = new URLSearchParams({month});
    const next = await api("/learning/report?" + query);
    if (evidenceFlow.reports.get(month) === previous && JSON.stringify(next) !== JSON.stringify(previous)) {
      evidenceFlow.reports.set(month,next);
      if (visibleEvidenceMonth() === month) refreshLearningViews();
    }
  } catch (error) {
    evidenceFlow.errors.set(month,error.message);
    if (!previous && visibleEvidenceMonth() === month) refreshLearningViews();
  } finally {
    evidenceFlow.requests.delete(month);
  }
}
function learningPlaceholder() {
  if (standalone) return panel("学习成效",body('<p class="quiet">启动本地服务后，可查看 K09、K10 子技能的学习证据并开始定向验证。当前为界面预览。</p>'));
  const error = evidenceFlow.errors.get(visibleEvidenceMonth());
  if (error) return panel("学习成效",body(`<p class="feedback error" role="status">${h(error)}</p>${action("retry-learning-report","重新加载")}`));
  return panel("学习成效",body('<p class="quiet" role="status">正在读取定向验证证据…</p>'));
}
function learningMonthPicker() {
  if (standalone) return "";
  return `<form class="evidence-toolbar" data-form="learning-month">
    <label for="learningMonth">成效统计月份</label>
    <input class="inline-select" id="learningMonth" name="month" type="month" required
      value="${h(selectedEvidenceMonth())}" max="${h(currentEvidenceMonth())}">
    <button type="submit" class="btn sm">查看</button>
  </form>`;
}
function evidenceVariant(status) {
  if (["initial_supported","retention_and_transfer","supported"].includes(status)) return "pine";
  if (["conflicting_evidence","needs_practice","mixed","retention_gap","transfer_gap"].includes(status)) return "amber";
  return "";
}
function evidenceCoverage(report) {
  const coverage = report.coverage;
  const metrics = [
    ["本月已观测子技能",`${coverage.observed_subskills} / ${coverage.pilot_subskills}`,"项"],
    ["本月作答观察",coverage.observation_count,"次"],
    ["其中独立作答",coverage.independent_count,"次"],
    ["有可比前后测",coverage.paired_subskills,"项"]
  ];
  const displayMetrics = report.month === currentEvidenceMonth() ? metrics : metrics.map(([title,value,unit]) => [title.replace("本月","所选月"),value,unit]);
  const cells = displayMetrics.map(([label,value,unit]) => `<div><dt>${h(label)}</dt><dd class="num">${h(value)} <small>${h(unit)}</small></dd></div>`).join("");
  const period = `${dateOrTime(report.period_start)}至${dateOrTime(report.as_of)}`;
  const notes = report.interpretation ? `<details class="evidence-disclosure"><summary>延迟和迁移的观察范围</summary>
    <p>${h(report.interpretation.retention_scope)}</p><p>${h(report.interpretation.transfer_scope)}</p>
    <p class="quiet">题库版本 ${h(report.catalogue_version)} · 判定规则 ${h(report.observation_rule_version)}</p></details>` : "";
  return `<section class="panel evidence-summary"><header class="panel-head"><h2 class="panel-title">学习成效</h2><span class="panel-note">${h(period)} · K09 / K10 试点</span></header>
    <dl class="evidence-coverage">${cells}</dl>
    ${body('<p>覆盖统计使用所选月内的记录，以下判断使用截至所选月底或当前日期的试点累计记录。独立判定采用首次无提示作答。</p>' + notes)}
  </section>`;
}
function basisLink(ids) {
  if (!ids?.length) return "";
  return `<button class="linklike quiet" type="button" data-action="trace-learning-basis" data-value="${h(JSON.stringify(ids))}">查依据（${ids.length}）</button>`;
}
function evidenceDimensions(dimensions) {
  return `<dl class="evidence-dimensions">${Object.entries(DIMENSIONS).map(([key,label]) => {
    const metric = dimensions[key];
    return `<div><dt>${label}</dt><dd><strong>${h(metric.label)}</strong><p class="quiet">${h(metric.reason)}</p>${basisLink(metric.basis_ids)}</dd></div>`;
  }).join("")}</dl>`;
}
function comparisonRow(comparison) {
  if (!comparison) return "";
  const outcome = row => row ? `${dateOrTime(row.submitted_at || row.date)} ${row.correct ? "正确" : "错误"}` : "";
  const pair = comparison.before && comparison.after ? `<p class="quiet">${h(outcome(comparison.before))} → ${h(outcome(comparison.after))}</p>` : "";
  return `<div><h4>${h(CHANGE_STATES[comparison.status] || "前后比较")}</h4><p class="quiet">${h(comparison.reason)}</p>${pair}${basisLink(comparison.basis_ids)}</div>`;
}
function contradictions(skill) {
  const descriptions = Object.entries(skill.dimensions).filter(([,dimension]) => dimension.status === "mixed").map(([key,metric]) => {
    const sample = skill.observations.filter(observation => metric.basis_ids.includes(observation.id));
    const correct = sample.filter(observation => observation.correct).length;
    return `<li>${DIMENSIONS[key]}有 ${correct} 条通过、${sample.length - correct} 条未通过。 ${basisLink(metric.basis_ids)}</li>`;
  });
  if (!descriptions.length && skill.status !== "conflicting_evidence") return "";
  return `<div class="evidence-warning"><h4>存在矛盾证据</h4>${descriptions.length ? `<ul>${descriptions.join("")}</ul>` : "<p>独立验证结果不一致，继续用等价题核对。</p>"}</div>`;
}
function patternRows(patterns) {
  if (!patterns?.length) return "";
  return `<div class="evidence-patterns"><h4>失误线索</h4><ul>${patterns.map(pattern => {
    const status = pattern.status_label || PATTERN_STATES[pattern.status];
    return `<li>${h(pattern.label)} · ${h(pattern.count)} 次${status ? " · " + h(status) : ""} ${basisLink(pattern.basis_ids)}</li>`;
  }).join("")}</ul></div>`;
}
function observationMarkup(item) {
  const signal = SIGNALS[item.signal] || item.signal_label || "作答记录";
  const elapsed = Number.isFinite(item.elapsed_seconds) ? ` · ${item.elapsed_seconds} 秒` : "";
  const prompt = item.prompt ? `<details><summary>查看题面与判分</summary><div class="evidence-response"><p class="probe-prompt">${h(item.prompt)}</p>
    <p>选择 ${h(item.selected_option?.text || "—")}</p><p>正确选项 ${h(item.correct_option?.text || "—")}</p>
    <p>${h(item.explanation || item.feedback)}</p></div></details>` : "";
  return `<article class="evidence-record" data-observation="${h(item.id)}" tabindex="-1"><div class="row">
    ${tag(signal,item.signal === "independent" ? "pine" : "")}
    ${tag(item.correct ? "正确" : "错误",item.correct ? "pine" : "amber")}
    <time class="quiet" datetime="${h(item.submitted_at)}">${h(dateOrTime(item.submitted_at))}${h(elapsed)}</time></div>
    <p class="quiet">${h(item.family_label || item.family)} · ${h(item.variant)} · 题目版本 ${h(item.version)}</p>
    ${item.criterion_label ? `<p class="quiet">${h(item.criterion_label)}</p>` : ""}
    ${item.family === "retention" ? `<p class="quiet">${item.retention_eligible ? "符合延迟保持的独立判定条件" : "本次保留为复测记录"}${Number.isFinite(item.delay_hours) ? ` · 可观察间隔 ${item.delay_hours.toFixed(1)} 小时` : ""}</p>` : ""}${prompt}</article>`;
}
function evidenceCard(skill, open, historical) {
  const next = skill.next_probe;
  const canStart = !historical && nextAvailable(next);
  const checkDate = next?.available_at && !nextAvailable(next) ? ` · ${dateOrTime(next.available_at)}可用` : "";
  const label = next?.family ? probeLabel(next.kind) : "下一步判断";
  const button = canStart ? action("open-probe",next.resume_pending ? "继续验证" : "开始验证",{value:skill.id,css:"primary sm"}) : "";
  const observations = skill.observations || [];
  const summary = observations.length > 0 ?
    `<details class="evidence-disclosure"${open ? " open" : ""}><summary>查看证据（${observations.length} 条）</summary>${observations.map(observationMarkup).join("")}</details>` :
    '<p class="quiet">暂无可查的定向验证记录。</p>';
  return `<section class="panel evidence-card${open ? " is-focused" : ""}" data-skill="${h(skill.id)}" tabindex="-1">
    <header class="panel-head"><div><span class="evidence-topic">${h(skill.topic_id)} · ${h(topicName(skill.topic_id))}</span><h3>${h(skill.title)}</h3></div>
    <div>${tag(skill.status_label,evidenceVariant(skill.status) + " evidence-status")}</div></header>
    ${body(`<p class="quiet">累计 ${h(skill.sample_count)} 条作答，其中 ${h(skill.independent_count)} 条独立作答，${h(skill.new_count)} 条来自所选月。${skill.claim ? " " + h(skill.claim) : ""} ${basisLink(skill.basis_ids)}</p>
    ${evidenceDimensions(skill.dimensions)}${contradictions(skill)}${comparisonRow(skill.before_after)}${patternRows(skill.patterns)}
    ${summary}
    <div class="evidence-next"><div><h4>下一步验证 · ${h(label + checkDate)}</h4><p class="quiet">${h(next?.reason || "尚无建议。")}</p>${historical ? `<p class="quiet">切回当前月份可开始验证。</p>` : ""}</div>${button}</div>`)}
  </section>`;
}
function learningReportContent() {
  const report = evidenceFlow.reports.get(selectedEvidenceMonth());
  if (!report) return learningPlaceholder();
  const historical = selectedEvidenceMonth() !== currentEvidenceMonth();
  return evidenceCoverage(report) + report.subskills.map(skill => evidenceCard(skill,evidenceFlow.focusedSkill === skill.id,historical)).join("");
}

function probePicker() {
  const report = evidenceFlow.reports.get(currentEvidenceMonth());
  if (!report) return learningPlaceholder();
  const selected = learningSkill(evidenceFlow.skillId);
  const options = report.subskills.map(skill => `<button class="quiz-card ${skill.id === selected?.id ? "is-selected" : ""}" type="button" data-action="pick-probe" data-value="${h(skill.id)}" aria-pressed="${skill.id === selected?.id}">
    <h3>${h(skill.title)}</h3><p>${h(skill.topic_id)} · ${h(topicName(skill.topic_id))}</p>${tag(skill.status_label,evidenceVariant(skill.status))}</button>`).join("");
  const choices = `<div class="probe-choices" aria-label="选择子技能">${options}</div>`;
  if (!selected) return choices;
  const next = selected.next_probe;
  const when = next?.available_at && !nextAvailable(next) ? `<p class="quiet">可开始时间 ${h(dateOrTime(next.available_at))}</p>` : "";
  const start = nextAvailable(next) ? action("issue-probe",next.resume_pending ? "继续验证" : "开始定向验证",{value:selected.id,css:"primary",write:true}) : "";
  const brief = nextAvailable(next) ?
    (next.resume_pending ? "<p>可以继续之前的作答。</p>" : "<p>完成一题后，可在学习报告查看这次观察。</p>") :
    `<p>${h(next?.reason || "等下一次验证建议。")}</p>`;
  return choices + panel(selected.title,body(brief + when + start),next?.family ? probeLabel(next.kind) : "验证建议");
}
function probeQuestion(attempt) {
  const options = attempt.options.map(option => `<label class="opt"><input type="radio" name="option" value="${h(option.id)}" required><span>${h(option.text)}</span></label>`).join("");
  const hint = evidenceFlow.hint || attempt.hint;
  const explanations = hint?.text ? `<p>${h(hint.text)}</p>` : "";
  const hintButton = !hint && attempt.hints?.length ? action("request-probe-hint","查看提示") : "";
  const assistance = hintButton ? '<p class="quiet">查看提示后，本次作答会归为辅助练习。</p>' : "";
  const hintUsed = hint || attempt.help_used ? `<div class="probe-note">${explanations}<p class="quiet">提示已使用，本次作答会归为辅助练习。</p></div>` : "";
  return `<section class="panel probe-session">
    <header class="panel-head"><h2 class="panel-title">${h(learningSkill(attempt.skill_id)?.title || "作答")}</h2><span class="panel-note">${h(attempt.family_label || probeLabel(attempt.kind))} · ${h(dateOrTime(attempt.expires_at))}截止</span></header>
    <form class="form" data-form="submit-probe">
      <fieldset class="fieldset probe-options"><legend class="probe-prompt">${h(attempt.prompt)}</legend>${options}</fieldset>
      <div class="probe-hint" id="probeHint" role="status">${hintUsed}</div>
      <div class="form-actions"><button type="submit" class="btn primary">提交作答</button>${hintButton}</div>
      <div id="probeHintHelp">${assistance}</div>
    </form>
  </section>`;
}
function probeResult(observation, skill) {
  const kind = SIGNALS[observation.signal] || "作答记录";
  const state = skill ? tag(skill.status_label,evidenceVariant(skill.status)) : "";
  return `<section class="panel probe-session"><header class="panel-head"><h2 class="panel-title">验证结果</h2><span class="panel-note">${h(skill?.title || "")}</span></header>
    ${body(`<div class="row"><strong>${observation.correct ? "回答正确" : "回答有误"} · ${h(kind)}</strong>${state}</div>
    <p>${h(observation.explanation || observation.feedback)}</p>
    ${observationMarkup(observation)}
    <div class="form-actions">${action("report-probe-result","查看更新后的学习报告",{value:skill?.id,css:"primary"})}${action("reset-probe","选择下一项验证")}</div>`)}
  </section>`;
}
function probeContent() {
  const {attempt,result} = evidenceFlow;
  if (result) return probeResult(result,learningSkill(result.skill_id || attempt.skill_id));
  if (attempt) return probeQuestion(attempt);
  return probePicker();
}
function probeView() {
  const active = evidenceFlow.attempt && !evidenceFlow.result;
  const navigation = active ? action("reset-probe","返回验证选择") : link("quiz","返回测验中心");
  return heading("定向验证","每次针对一个子技能。作答结果和使用提示的情况会更新学习成效报告。",navigation,`K09 / K10 · 学习证据试点`) +
    `<div class="section-stack" id="learningProbe">${probeContent()}</div>`;
}
function focusProbeForm() {
  const element = $("#learningProbe .panel h2");
  if (!element) return;
  element.tabIndex = -1;
  element.focus();
}
function resetLearningProbe() {
  evidenceFlow.attempt = null;
  evidenceFlow.hint = null;
  evidenceFlow.result = null;
  evidenceFlow.skillId = null;
}
function startLearningSkill(id) {
  if (evidenceFlow.attempt?.skill_id !== id || evidenceFlow.result) {
    evidenceFlow.attempt = null;
    evidenceFlow.hint = null;
    evidenceFlow.result = null;
  }
  evidenceFlow.skillId = id;
}

Object.assign(VIEWS,{probe:probeView});
Object.assign(ACTIONS,{
  "retry-learning-report":() => { void loadLearningReport(); },
  "trace-learning-basis":(button,value) => {
    const ids = new Set(JSON.parse(value));
    const details = $(".evidence-disclosure",button.closest(".evidence-card"));
    if (!details) return;
    details.open = true;
    const records = $$(".evidence-record",details);
    records.forEach(record => record.classList.toggle("is-basis",ids.has(record.dataset.observation)));
    records.find(record => ids.has(record.dataset.observation))?.focus();
  },
  "browse-probes":() => {
    if (controller.pending) return;
    resetLearningProbe();
    go("probe");
  },
  "open-probe":(button,id) => {
    startLearningSkill(id);
    go("probe");
  },
  "pick-probe":(button,id) => {
    startLearningSkill(id);
    refreshLearningViews();
    const chosen = $$(".probe-choices button").find(element => element.dataset.value === id);
    chosen?.focus();
  },
  "issue-probe":(button,id) => perform(button,async () => {
    const attempt = await api("/learning/probes","POST",{skill_id:id});
    if (evidenceFlow.skillId !== id) return;
    evidenceFlow.attempt = attempt;
    evidenceFlow.hint = null;
    evidenceFlow.result = null;
    if (controller.route === "probe") {
      render();
      focusProbeForm();
    }
  }),
  "request-probe-hint":button => perform(button,async () => {
    const attempt = evidenceFlow.attempt;
    const result = await api(`/learning/probes/${encodeURIComponent(attempt.id)}/help`,"POST",{});
    if (evidenceFlow.attempt?.id !== attempt.id) return;
    evidenceFlow.hint = result.hint;
    const panel = $("#probeHint");
    if (panel) {
      panel.innerHTML = `<div class="probe-note"><p>${h(result.hint.text)}</p><p class="quiet">提示已使用，本次作答会归为辅助练习。</p></div>`;
      $("#probeHintHelp").replaceChildren();
      button.hidden = true;
      panel.tabIndex = -1;
      panel.focus();
    }
  }),
  "reset-probe":() => {
    if (controller.pending) return;
    resetLearningProbe();
    render();
    $(".probe-choices button")?.focus();
  },
  "report-probe-result":(button,id) => {
    evidenceFlow.month = null;
    evidenceFlow.focusedSkill = id;
    go("report");
  }
});
Object.assign(FORMS,{
  "learning-month":form => {
    const value = form.get("month");
    if (!/^\d{4}-\d{2}$/.test(value) || value > currentEvidenceMonth()) {
      throw new Error("请选择有效月份，最晚可选择当前月。");
    }
    evidenceFlow.month = value;
    evidenceFlow.focusedSkill = null;
    refreshLearningViews();
    void loadLearningReport();
  },
  "submit-probe":async form => {
    const attempt = evidenceFlow.attempt;
    const answer = form.get("option");
    const result = await api(`/learning/probes/${encodeURIComponent(attempt.id)}/submit`,"POST",{option_id:answer});
    evidenceFlow.reports.set(result.report.month,result.report);
    evidenceFlow.result = result.observation;
    if (controller.route === "probe") {
      render();
      focusProbeForm();
      setMessage("验证记录已加入学习报告。");
    } else refreshLearningViews();
  }
});
