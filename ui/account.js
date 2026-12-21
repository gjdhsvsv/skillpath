"use strict";

const EXPORT_LABELS = {
  pending:"等待处理",running:"正在准备",ready:"可下载",failed:"生成失败",unavailable:"已过期或失效"
};
const CONSENT_FIELDS = {
  plan:{title:"计划候选生成",help:"允许模型使用排程所需的学习目标和时间偏好。"},
  journal:{title:"日志困难分析",help:"允许模型分析你提交的学习日志。"}
};
const watchedExports = new Set();
let accountDeadlineTimer;
const beijingClock = new Intl.DateTimeFormat("zh-CN",{
  year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",
  hourCycle:"h23",timeZone:"Asia/Shanghai"
});
function beijingTime(value) {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? beijingClock.format(timestamp) + "（北京时间）" : "—";
}
function datetimeMarkup(value) {
  return `<time datetime="${h(value)}">${h(beijingTime(value))}</time>`;
}
async function showDeletedAccount() {
  try {
    const next = await api(statePath(controller.route));
    if (next.account.status !== "deleted") return false;
    const dialog = $("#dialog");
    if (dialog.open) dialog.close("cancel");
    update(next,"撤销期限已结束，账户已清理。");
    return true;
  } catch {
    return false;
  }
}
function bindAccountDeadline(route) {
  clearTimeout(accountDeadlineTimer);
  const {account} = controller.state;
  if (standalone || route !== "account" || account.status !== "pending_deletion") return;
  const deadline = Date.parse(account.deletion_due_at);
  if (!Number.isFinite(deadline)) return;
  const current = () => controller.route === "account" &&
    controller.state.account.deletion_due_at === account.deletion_due_at;
  const checkDeadline = async () => {
    if (!current()) return;
    if (!await showDeletedAccount() && current()) accountDeadlineTimer = setTimeout(checkDeadline,60_000);
  };
  const delay = Math.min(2_147_483_647,Math.max(1000,deadline - Date.now() + 500));
  accountDeadlineTimer = setTimeout(checkDeadline,delay);
}

function exportJobList() {
  const jobs = [...controller.exports.values()].reverse();
  if (!jobs.length) return '<p class="quiet">暂无导出记录。</p>';
  return `<ul class="export-list">${jobs.map(job => {
    const label = EXPORT_LABELS[job.status] || "待刷新";
    const variant = job.status === "ready" ? "pine" : job.status === "failed" ? "amber" : "";
    const metadata = (job.requested_at ? `<p class="quiet">申请 ${datetimeMarkup(job.requested_at)}</p>` : "") +
      (job.ready_at ? `<p class="quiet">生成 ${datetimeMarkup(job.ready_at)}</p>` : "") +
      (job.expires_at ? `<p class="quiet">下载期限 ${datetimeMarkup(job.expires_at)}</p>` : "");
    const ready = job.status === "ready" && job.download_url;
    const download = ready ? action("export-download","下载 ZIP",{value:job.id,css:"sm primary",write:true}) : "";
    const problem = typeof job.error === "string" ? job.error : job.error?.message;
    const help = job.status === "unavailable" ? "可重新申请导出。" : job.status === "failed" ? (problem || "可重新申请导出。") : "";
    return `<li class="export-job"><div class="row"><strong>个人数据包 · JSON / CSV</strong>${tag(label,variant)}</div>
      ${metadata}${help ? `<p class="quiet">${h(help)}</p>` : ""}${download}</li>`;
  }).join("")}</ul>`;
}
function exportPanel() {
  const entries = `<div class="export-content"><p>导出包包含目标、可用时间、学习日志、测验证据、计划和月报。</p>
    <p class="quiet">自申请起 24 小时内有效。删除日志会使含旧记录的导出包失效。已下载的副本仍在你的设备上，请自行保管或删除。</p>
    <div class="form-actions">${action("export","申请导出",{css:"primary",write:true})}${action("export-refresh","刷新导出状态",{write:true})}</div>
    <div id="exportJobs" aria-live="polite">${exportJobList()}</div></div>`;
  return panel("导出我的数据",body(entries),"ZIP");
}
function journalDeletionPanel(today) {
  return panel("按日期删除学习日志",`<form class="form" data-form="delete-range">
    <p class="quiet">选择包含起止日期的区间，先查看将删除的日志、困难标签和关联数据。</p>
    <div class="field-inline"><div class="field"><label for="deleteFrom">起始日期</label><input required type="date" id="deleteFrom" name="start" max="${h(today)}"></div>
    <div class="field"><label for="deleteTo">结束日期</label><input required type="date" id="deleteTo" name="end" max="${h(today)}"></div></div>
    <div class="row"><button type="submit" class="btn danger"${standalone ? " disabled" : ""}>查看删除影响</button>${link("journal","前往单条日志")}</div></form>`);
}
function accountConsents(account) {
  return {plan:account.consents?.plan === true,journal:account.consents?.journal === true};
}
function consentPanel(account) {
  const consents = accountConsents(account);
  const scopes = Object.entries(CONSENT_FIELDS).map(([id,meta]) => {
    const enabled = consents[id];
    const text = (enabled ? "撤销" : "开启") + (id === "plan" ? "计划授权" : "日志授权");
    return `<div class="block-row"><div class="row"><strong>${h(meta.title)}</strong>${tag(enabled ? "已授权" : "未授权",enabled ? "pine" : "")}</div>
      <p class="quiet">${h(meta.help)}</p><div class="form-actions">${action("consent-scope",text,{value:id,css:"sm",write:true})}</div></div>`;
  }).join("");
  const reminder = account.confirm_scopes ? body('<p>旧记录中无法确认的用途已关闭。如需使用，请逐项重新授权。</p>') : "";
  return panel("模型授权",reminder + scopes + body('<p class="quiet">撤销后暂停该用途的新模型调用，历史结果保留。本地原型使用规则与预审内容。</p>'));
}
function deletionPanel(account) {
  const pending = account.status === "pending_deletion";
  const controls = pending ? `<div class="account-deadline"><strong>撤销截止</strong><p>${datetimeMarkup(account.deletion_due_at)}</p></div>
    <p class="quiet">冷静期内可继续学习、导出数据并撤销注销。截止后清理账户和个人资料。</p>
    ${action("cancel-delete","撤销注销申请",{write:true})}` :
    `<p>申请后进入 7 天冷静期。可在截止前撤销，期满清理账户数据。</p>
    ${action("request-delete","申请注销账户",{css:"danger",write:true})}`;
  return panel("注销账户",body(controls),pending ? "冷静期中" : "");
}
function accountView() {
  const {account,today} = controller.state;
  if (account.status === "deleted") {
    return heading("账户已注销","该演示账户的冷静期已结束。") +
      panel("账户状态",body("<p>个人数据与导出包已清理。</p>"));
  }
  const privacy = panel("数据保留范围",body(`<p class="quiet"><strong>单独删除</strong> · 学习日志及关联困难标签。</p>
    <p class="quiet"><strong>随账户一并清理</strong> · 测验作答、评分和学习证据。</p>
    <p class="quiet">已封存月报保留原统计并标记日志变更。账户注销到期后统一清理。</p>${link("report","查看月报","sm")}`));
  return heading("账户与数据","导出个人记录、管理学习日志与模型授权，或申请注销账户。","","个人数据") +
    `<div class="report-grid account-grid"><div class="section-stack">${exportPanel()}${journalDeletionPanel(today)}</div>
    <aside class="section-stack">${deletionPanel(account)}${consentPanel(account)}${privacy}</aside></div>`;
}

function showExportStatus() {
  const surface = $("#exportJobs");
  if (!surface) return;
  const focusedExport = document.activeElement?.dataset.action === "export-download" ? document.activeElement.dataset.value : null;
  surface.innerHTML = exportJobList();
  if (focusedExport) $$('[data-action="export-download"]',surface).find(button => button.dataset.value === focusedExport)?.focus();
}
function exportPending(job) {
  return job && ["pending","running"].includes(job.status);
}
function syncExports(rows) {
  controller.exports = new Map(rows.map(job => [job.id,job]));
  for (const job of controller.exports.values()) if (exportPending(job)) void watchExport(job.id);
}
async function watchExport(id) {
  if (watchedExports.has(id)) return;
  watchedExports.add(id);
  try {
    for (let tries = 0; tries < 32 && exportPending(controller.exports.get(id)); tries++) {
      await new Promise(resolve => setTimeout(resolve,tries < 8 ? 600 : 1500));
      const previous = controller.exports.get(id);
      if (!exportPending(previous)) return;
      try {
        const job = await api("/exports/" + encodeURIComponent(id));
        if (controller.exports.get(id) !== previous) continue;
        controller.exports.set(id,job);
        if (job.status !== previous.status || job.ready_at !== previous.ready_at) showExportStatus();
      } catch (error) {
        if (error.code === "account_deleted" && await showDeletedAccount()) return;
        if (![404,410].includes(error.status) || controller.exports.get(id) !== previous) continue;
        controller.exports.set(id,{...previous,status:"unavailable",download_url:null});
        showExportStatus();
        return;
      }
    }
  } finally {
    watchedExports.delete(id);
  }
}
async function requestExport() {
  const job = await api("/exports","POST",{});
  controller.exports.set(job.id,job);
  showExportStatus();
  setMessage("已申请导出。文件生成后可在这里下载。");
  if (exportPending(job)) void watchExport(job.id);
}
async function refreshAccountData() {
  const next = await api(statePath(controller.route));
  update(next,"导出状态已刷新。");
}
async function downloadExport(id) {
  const job = controller.exports.get(id);
  if (job?.status !== "ready") return;
  const response = await fetch(`/api/exports/${encodeURIComponent(id)}/download`);
  if (!response.ok) {
    if (response.status === 401 && controller.session?.required) {
      restartSession();
      return;
    }
    if (response.status === 410) {
      if (!await showDeletedAccount()) throw new Error("账户已注销。刷新后可查看状态。");
      return;
    }
    if (response.status === 404) {
      controller.exports.set(id,{...job,status:"unavailable",download_url:null});
      showExportStatus();
      throw new Error("此导出已过期或失效，可以重新申请。");
    }
    throw new Error("暂时无法下载导出包，请刷新状态后重试。");
  }
  const url = URL.createObjectURL(await response.blob());
  const file = document.createElement("a");
  file.href = url;
  file.download = "skillpath-" + (job.requested_at?.slice(0,10) || "export") + ".zip";
  file.click();
  setTimeout(() => URL.revokeObjectURL(url),5000);
  setMessage("已将 ZIP 交给浏览器保存。");
}

function confirmAccountAction(title, markup, label) {
  const dialog = $("#dialog");
  if (dialog.open) return Promise.resolve(false);
  $("#message").textContent = "";
  $("#toast").classList.remove("on");
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = markup;
  $("#modalOk").textContent = label;
  dialog.returnValue = "cancel";
  return new Promise(resolve => {
    dialog.addEventListener("close",() => resolve(dialog.returnValue === "confirm"),{once:true});
    dialog.showModal();
    $('button[value="cancel"]',dialog).focus();
  });
}
function journalImpact(impact, scope, changed) {
  const topics = impact.affected_topic_ids.map(id => topicName(id));
  const months = impact.sealed_months;
  const summary = [
    ["日志正文和自报时长",impact.matched_count],
    ["关联困难标签",impact.difficulty_tag_count],
    ["失效的导出包",impact.affected_exports],
    ["涉及本月月报的日志",impact.live_month_count]
  ];
  return `<div class="delete-impact">
    ${changed ? '<p class="feedback" role="status">原预览已失效，请核对更新后的影响。</p>' : ""}
    <p>${h(scope)}。确认后永久删除所列日志。</p>
    ${controller.session?.required ? '<p class="quiet">本次预览在当前会话内有效 10 分钟。日志或导出状态变化后需重新核对。</p>' : ""}
    <dl class="impact-totals">${summary.map(([label,quantity]) => `<div><dt>${h(label)}</dt><dd>${h(quantity)}</dd></div>`).join("")}</dl>
    <p class="quiet"><strong>困难与排程</strong> · ${topics.length ? h(topics.join("、")) + "。下次排程使用剩余的已确认困难标签。" : "关联知识点 0 项。"}</p>
    <p class="quiet"><strong>本月月报</strong> · 按剩余日志重新统计自报时长和困难配对。</p>
    <p class="quiet"><strong>已封存月报</strong> · ${months.length ? h(months.join("、")) + "保留原统计，并标记日志变更。" : "受影响 0 份。"}</p>
    <p class="quiet"><strong>测验证据</strong> · 作答和分数仍作为掌握度和保持率依据。</p>
  </div>`;
}
function publishJournalDeletion(next) {
  if (controller.journal && !next.logs.some(item => item.id === controller.journal)) controller.journal = null;
  const archived = next.sealed_months?.length ? `已标记 ${next.sealed_months.length} 份封存月报。` : "";
  const exports = next.invalidated_exports ? `${next.invalidated_exports} 份导出已失效。` : "";
  update(next,`已删除 ${next.deleted_count} 条日志并撤销该批日志的困难标签。${archived}${exports}`);
}
async function previewJournalDeletion(previewPath,deletePath,data,scope) {
  let changed = false;
  while (true) {
    const impact = await api(previewPath,"POST",data);
    if (impact.matched_count === 0) {
      setMessage("该日期范围内没有可删除的日志。");
      return;
    }
    const confirmed = await confirmAccountAction("核对日志删除影响",journalImpact(impact,scope,changed),"永久删除");
    if (!confirmed) return;
    try {
      const next = await api(deletePath,"DELETE",{preview_token:impact.preview_token});
      publishJournalDeletion(next);
      return;
    } catch (error) {
      if (error.code !== "delete_preview_stale") throw error;
      changed = true;
    }
  }
}
async function deleteSingleJournal(id) {
  const journal = controller.state.logs.find(row => row.id === id);
  if (!journal) return;
  const path = "/journals/" + encodeURIComponent(id);
  await previewJournalDeletion(path + "/delete-preview",path,{},`${journal.date} 的日志`);
}
async function deleteJournalRange(form) {
  const start = form.get("start");
  const end = form.get("end");
  if (start > end) throw new Error("结束日期必须不早于起始日期。");
  const query = new URLSearchParams({start,end});
  await previewJournalDeletion("/journals/delete-preview","/journals?" + query,{start,end},`${start} 至 ${end}（含起止日期）`);
}

async function updateConsent(scope) {
  const permission = CONSENT_FIELDS[scope];
  if (!permission) return;
  const enabled = !accountConsents(controller.state.account)[scope];
  await write("/account/consent","PATCH",{scope,enabled},`已${enabled ? "开启" : "撤销"}${permission.title}授权。`);
}
async function requestAccountDeletion() {
  const details = '<div class="delete-impact"><p>申请后进入 7 天冷静期，具体撤销截止时间将在账户页以北京时间显示。期间可继续学习、导出数据和撤销。</p><p>到期清理账户、学习日志、测验证据和个人报告，现有导出同时失效。</p></div>';
  if (!await confirmAccountAction("申请注销账户",details,"确认申请")) return;
  const next = await api("/account/deletion","POST",{});
  update(next,"已申请注销。撤销截止 " + beijingTime(next.account.deletion_due_at) + "。");
}
async function cancelAccountDeletion() {
  await write("/account/deletion","DELETE",{request_id:controller.state.account.deletion_request_id},"已撤销注销。账户可继续使用，之前删除的日志独立生效。");
}

function archivedReportPanel(history) {
  if (!history?.length) return "";
  function count(metric) {
    return !metric ? "未记录" : metric.questions ? `${h(metric.correct)} / ${h(metric.questions)}` : "无记录";
  }
  const rows = history.map(report => {
    const observed = report.observed;
    const title = report.sealed_at ? beijingTime(report.sealed_at) : "";
    const formal = observed?.formal_performance;
    const fixed = observed?.fixed_performance;
    const summary = group => group ? `即时 ${count(group.immediate)}<br>复习 ${count(group.delayed)}` : "未记录";
    const fixedText = fixed ? summary(fixed) : `旧口径合计<br>${summary(observed?.performance)}`;
    const legacy = report.version < 2 || !fixed;
    return `<tr><td title="${h(title)}">${h(report.month)}${legacy ? '<p class="quiet">旧版汇总</p>' : ""}</td>
      <td>${h(observed?.journal_count ?? report.journal_count)}</td><td>${summary(formal)}</td>
      <td>${fixedText}</td><td>${count(observed?.practice_activity)}</td>
      <td>${report.journal_data_changed ? tag("日志已变更","amber") : tag("已封存")}</td></tr>`;
  }).join("");
  const table = `<div class="table-wrap" role="region" aria-label="历史月报明细" tabindex="0"><table class="sealed-months"><thead><tr><th scope="col">月份</th><th scope="col">日志（条）</th>
    <th scope="col">正式题</th><th scope="col">固定题或旧版合计</th><th scope="col">练习</th><th scope="col">封存状态</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  return panel("历史月报",body('<p class="quiet">各栏按答对数 / 题数显示。旧版合计可能含正式题，不重复相加。未记录的分组不补算。</p>' + table));
}
