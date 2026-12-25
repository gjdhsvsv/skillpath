"use strict";

// SkillPath 2.0 coach mode: code editor, run button and immediate feedback.
// Plain DOM, no CDN, no build step. Loaded before app.js.

const coachEditorState = new Map(); // questionId -> textarea value

function coachQuizErrorLabel(error) {
  return (typeof quizErrorLabel === "function" ? quizErrorLabel(error) : error) || error;
}

function coachQuestionKind(question) {
  return question.kind || (question.answer_kind === "code" ? "write_function" : "predict_output");
}

function coachQuestionMarkup(question, index) {
  const legend = `<legend class="q-stem">${index + 1}. ${h(question.text)}</legend>`;
  const kind = coachQuestionKind(question);
  if (kind === "predict_output") {
    const instruction = question.answer_kind === "integer_list"
      ? "按顺序填写整数，用逗号分隔。空序列写 []，留空表示未作答。"
      : "填写一个整数，可附单位“次”或“条”。";
    const inputId = `quiz-answer-${index}`;
    return `<fieldset class="fieldset q-item">${legend}<div class="field quiz-response">
      <label for="${inputId}">答案</label><input id="${inputId}" name="${h(question.id)}" type="text" maxlength="400" autocomplete="off" spellcheck="false" aria-describedby="${inputId}-format">
      <p id="${inputId}-format" class="quiet">${instruction}</p></div></fieldset>`;
  }
  const inputId = `quiz-answer-${index}`;
  const starter = question.starter || "";
  const value = coachEditorState.get(question.id) ?? starter;
  const tests = (question.visible_tests || []).map(test =>
    `<li><code>${h(test.input)}</code> → <code>${h(test.expected)}</code></li>`).join("");
  const hints = (question.hints || []).map((hint, i) =>
    `<li>提示 ${i + 1}：${h(hint)}</li>`).join("");
  return `<fieldset class="fieldset q-item q-code" data-kind="${h(kind)}" data-question="${h(question.id)}">
    ${legend}
    <div class="field quiz-response">
      <label for="${inputId}">代码</label>
      <textarea id="${inputId}" name="${h(question.id)}" class="code-editor" rows="10" spellcheck="false"
        autocomplete="off" autocapitalize="off" wrap="off" aria-describedby="${inputId}-tests">${h(value)}</textarea>
      <p id="${inputId}-tests" class="quiet">可见测试：</p>
      <ul class="plain-list code-tests">${tests || "<li>本题没有可见测试。</li>"}</ul>
      <div class="form-actions">
        <button type="button" class="btn sm" data-action="coach-run" data-value="${h(question.id)}">运行可见测试</button>
        <span class="quiet" data-run-status="${h(question.id)}" role="status"></span>
      </div>
      <div class="code-run-output" data-run-output="${h(question.id)}" hidden></div>
      ${hints ? `<details class="report-details"><summary>查看提示</summary><ul class="plain-list">${hints}</ul></details>` : ""}
    </div>
  </fieldset>`;
}

function coachRememberEditors(root) {
  for (const area of root.querySelectorAll("textarea.code-editor")) {
    coachEditorState.set(area.name, area.value);
    area.addEventListener("input", () => coachEditorState.set(area.name, area.value));
  }
}

function coachReadCode(questionId) {
  const area = document.querySelector(`textarea[name="${CSS.escape(questionId)}"]`);
  return area ? area.value : (coachEditorState.get(questionId) || "");
}

async function coachRun(button, questionId) {
  const attempt = controller.attempt;
  if (!attempt || standalone) return;
  const output = document.querySelector(`[data-run-output="${CSS.escape(questionId)}"]`);
  const status = document.querySelector(`[data-run-status="${CSS.escape(questionId)}"]`);
  const code = coachReadCode(questionId);
  coachEditorState.set(questionId, code);
  button.disabled = true;
  if (status) status.textContent = "运行中…";
  try {
    const result = await api(`/quizzes/${encodeURIComponent(attempt.id)}/run`, "POST",
      {question_id: questionId, code});
    if (status) status.textContent = result.status === "pass" ? "可见测试通过" : (result.detail || result.status);
    if (output) {
      output.hidden = false;
      const rows = (result.tests || []).map(test =>
        `<li class="${test.passed ? "pass" : "fail"}">${test.passed ? "✓" : "✗"} <code>${h(test.input)}</code> 期望 <code>${h(test.expected)}</code>${test.passed ? "" : ` 实际 <code>${h(test.actual)}</code>`}</li>`).join("");
      output.innerHTML = `<ul class="plain-list code-tests">${rows || "<li>没有可见测试。</li>"}</ul><p class="quiet">运行 ${h(result.duration_ms)} 毫秒 · 不记分</p>`;
    }
  } catch (error) {
    if (status) status.textContent = error.message || "运行失败";
  } finally {
    button.disabled = false;
  }
}

function coachFeedbackMarkup(attempt, result) {
  if (!result || !Array.isArray(result.results)) return "";
  const rows = result.results.map((row, index) => {
    const question = attempt.questions.find(q => q.id === row.id);
    const failed = (row.tests || []).filter(t => !t.passed);
    const tests = failed.length ? `<ul class="plain-list code-tests">${failed.slice(0, 3).map(t =>
      `<li>✗ <code>${h(t.input)}</code> 期望 <code>${h(t.expected)}</code> 实际 <code>${h(t.actual)}</code></li>`).join("")}</ul>` : "";
    const explanation = row.explanation ? `<p class="quiet">${h(row.explanation)}</p>` : "";
    const next = row.next_action ? `<button type="button" class="btn sm" data-action="coach-practice" data-value="${h(result.remediation_id || "")}" data-error="${h(row.next_action.practice_error || "")}">练习这个错因</button>` : "";
    const label = row.correct ? "正确" : row.error_tag ? coachQuizErrorLabel(row.error_tag) : "错误";
    return `<li class="coach-feedback-item ${row.correct ? "pass" : "fail"}">
      <p><strong>${index + 1}. ${h(question ? question.text : row.id)}</strong> · ${h(label)}</p>
      ${tests}${explanation}<div class="form-actions">${next}</div></li>`;
  }).join("");
  const remediation = result.remediation_id && !result.remediation_resolved
    ? `<div class="form-actions"><button type="button" class="btn primary" data-action="coach-remediation" data-value="${h(result.remediation_id)}">开始矫正：讲解 + 变式</button></div>` : "";
  return `<section class="panel coach-feedback"><header class="panel-head"><h2 class="panel-title">逐题反馈与下一步</h2></header>
    <div class="panel-body"><ul class="plain-list">${rows}</ul>${remediation}</div></section>`;
}

async function coachStartRemediation(button, remediationId) {
  if (!remediationId || standalone) return;
  button.disabled = true;
  try {
    const data = await api(`/remediations/${encodeURIComponent(remediationId)}/start`, "POST", {});
    const quiz = data.practice_quiz;
    controller.attempt = quiz;
    controller.result = null;
    controller.remediationId = remediationId;
    controller.remediationExplanation = data.explanation || "";
    applySnapshot(quiz);
    render();
    setMessage("已生成针对性练习，答完后继续复测。");
  } catch (error) {
    setMessage(error.message || "无法开始矫正。", true);
  } finally {
    button.disabled = false;
  }
}

async function coachRetest(remediationId) {
  if (!remediationId || standalone) return;
  const created = await api(`/remediations/${encodeURIComponent(remediationId)}/retest`, "POST", {});
  const quiz = created.retest_quiz;
  controller.attempt = quiz;
  controller.result = null;
  controller.remediationId = remediationId;
  applySnapshot(quiz);
  render();
  setMessage("请完成复测检查。");
}

window.coachUI = {
  coachQuestionMarkup, coachRememberEditors, coachReadCode, coachRun, coachFeedbackMarkup,
  coachStartRemediation, coachRetest, coachQuestionKind,
};
