import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const [, , outDir, moduleDir, skillDir, python, ...flags] = process.argv;
const draft = flags.includes('--draft');
const moduleURL = pathToFileURL(path.join(moduleDir, '@oai/artifact-tool/dist/artifact_tool.mjs'));
const { Presentation, PresentationFile } = await import(moduleURL.href);
const deck = Presentation.create({ slideSize: { width: 1280, height: 720 } });
const ink = '#142A21';
const muted = '#496057';
const paper = '#F7F6EF';
const forest = '#123D30';
const leaf = '#D7EF9D';
const font = 'Microsoft YaHei';

function label(slide, value, x, y, width, height, options = {}) {
  const { size = 25, color = ink, bold = false, name = value } = options;
  const shape = slide.shapes.add({
    name,
    geometry: 'textbox',
    position: { left: x, top: y, width, height },
    fill: 'none',
    line: { fill: 'none', width: 0 },
  });
  shape.text = value;
  shape.text.style = { typeface: font, fontSize: size, color, bold, wrap: 'square',
    verticalAlignment: 'top', autoFit: 'none', insets: 0 };
}

function rule(slide, x, y, width, color = '#D8DFD4') {
  slide.shapes.add({ geometry: 'rect', name: 'Horizontal rule',
    position: { left: x, top: y, width, height: 2 }, fill: color,
    line: { fill: 'none', width: 0 } });
}

function page(title, notes, dark = false) {
  const slide = deck.slides.add();
  slide.background.fill = dark ? forest : paper;
  if (title) label(slide, title, 64, 50, 1152, 70,
    { size: 41, bold: true, color: dark ? '#FFFFFF' : ink, name: 'Slide title' });
  slide.speakerNotes.text = notes;
  return slide;
}

async function asset(slide, folder, name, alt, left, top, width, height) {
  const filename = path.join(root, folder, 'phase2', `${name}.png`);
  try {
    const blob = await fs.readFile(filename);
    slide.images.add({ blob, contentType: 'image/png', alt, fit: 'contain',
      position: { left, top, width, height } });
  } catch (error) {
    if (!draft || error.code !== 'ENOENT') throw error;
    label(slide, `[${name}]`, left + 14, top + 14, width - 28, 32,
      { size: 18, color: '#71877E', name: alt });
  }
}

function item(slide, heading, detail, x, y, width, options = {}) {
  const { dark = false, detailHeight = 78 } = options;
  label(slide, heading, x, y, width, 42,
    { size: 26, bold: true, color: dark ? leaf : forest });
  label(slide, detail, x, y + 45, width, detailHeight,
    { size: 21, color: dark ? '#F2F5EE' : muted });
}

{
  const slide = page(null, '0:00–0:30  梁瀚文（拟）。\nSkillPath 用 24 个 Python 基础知识点演示个人学习计划、练习和复习。本阶段用月报、状态机和接口展示学习证据怎样进入系统，也回应老师对账户生命周期的建议。', true);
  label(slide, '系统分析与设计  Assignment 2', 64, 100, 550, 35, { size: 21, color: leaf });
  label(slide, 'SkillPath', 64, 170, 520, 106, { size: 76, bold: true, color: '#FFFFFF' });
  label(slide, '第二阶段系统设计', 68, 286, 495, 62, { size: 42, bold: true, color: '#FFFFFF' });
  label(slide, '24 个 Python 基础知识点的学习与复习', 70, 366, 470, 72, { size: 25, color: '#F2F5EE' });
  rule(slide, 70, 515, 365, '#3C6B55');
  label(slide, '第31组  梁瀚文  李佳雨', 70, 540, 460, 44, { size: 25, color: leaf });
  await asset(slide, 'ui', 'UI02_today', 'SkillPath 今日首页', 570, 95, 650, 510);
}

{
  const slide = page('评审反馈与设计改进', '0:30–1:15  梁瀚文（拟）。\n评审希望报告更能反映实际学习状态，并补充账户生命周期和状态图。请看受控样例。学习完成后的同日关联测验答对 3/3，距最近一次站内接触至少 24 小时且符合条件的复测累计答对 6/9 题。两组展示各自分母，样例用于核对统计口径。');
  item(slide, '学习效果分开统计', '受控样例的即时测验答对 3/3。\n至少间隔 24 小时的复测答对 6/9。', 64, 146, 390);
  rule(slide, 64, 287, 365);
  item(slide, '掌握与复习独立显示', '知识点并列展示掌握状态和复习日期。\n测验证据可回查。', 64, 314, 390);
  rule(slide, 64, 456, 365);
  item(slide, '账户操作有独立入口', '查看导出状态、预览日志删除影响，并在期限内撤回注销。', 64, 480, 390);
  await asset(slide, 'ui', 'UI10_report', '受控样例的即时测验、延迟复测与趋势', 470, 136, 746, 502);
}

{
  const slide = page('掌握状态与复习状态', '1:15–2:15  梁瀚文（拟）。\n第 1 天答对 3/3，只有一个证据日，掌握状态是学习中，当时已经安排复习。第 2 天答对 2/3 后窗口是 5/6，即 83.3%，达到掌握门槛。再次到期时，节点仍显示已掌握和 83.3%，同时提示复习到期。用图说明两个区域及有效测验如何更新分数和复习日期。参考 Dunlosky 等人 2013，https://pubmed.ncbi.nlm.nih.gov/26173288/');
  await asset(slide, 'models', 'G05_mastery_state', '掌握与复习的并行状态机', 60, 130, 796, 523);
  item(slide, '第 1 天答对 3/3', '掌握状态为学习中，已安排复习。', 888, 154, 325);
  item(slide, '第 2 天答对 2/3', '5/6（83.3%），达到掌握门槛。', 888, 311, 325);
  item(slide, '复习到期', '同时显示已掌握与到期。\n分数保持 83.3%。', 888, 468, 325);
}

{
  const slide = page('候选校验与计划发布', '2:15–3:10  梁瀚文（拟）。\n本机按规则排程。目标模型只提供候选，先验证回复完整性和 JSON Schema，再和规则候选共用时段、80% 负荷、前置、白名单等业务校验。模型不可用时用规则方案。发布时对照草稿和当前资料、计划版本及修订号，同时检查保护任务。冲突后保留现有计划并重新预览。交给李佳雨。\n备查  DeepSeek JSON Output  https://api-docs.deepseek.com/guides/json_mode/');
  await asset(slide, 'models', 'G08_plan_sequence', '计划预览与比较并交换发布', 65, 126, 785, 537);
  item(slide, '模型提供候选', '校验模型结构与业务规则。\n模型不可用时走规则排程。', 880, 151, 329);
  item(slide, '发布事务核对版本', '比较并交换版本。\n保留已开始、历史及锁定任务。', 880, 310, 329);
  item(slide, '冲突时保留当前计划', '重新预览后再确认。\n有效发布追加一个版本。', 880, 469, 329);
}

{
  const slide = page('课程试点与本机原型', '3:10–4:15  李佳雨（拟）。\n课程试点目标是同一台主机、同一个应用实例。现有 HTML、CSS 和 JavaScript 通过 HTTPS 同源连接目标 FastAPI 应用。SQLite 使用持久卷并备份，调度在同机处理封账、导出和到期注销。试点将复核账户隔离、锁等待和恢复。本机原型使用 Python 标准库与 SQLite 单档案。发题时冻结题目和答案，同一答卷重试返回原结果。作答、计分和证据在同一事务保存。\n备查  C4 Model  https://c4model.com/diagrams');
  await asset(slide, 'models', 'G03_deployment', '本机演示与单主机课程试点', 62, 124, 780, 530);
  item(slide, '课程试点', '单主机、单实例。\nHTML / JS 与 FastAPI 同源。\n统一通过 HTTPS 访问。', 875, 158, 335);
  item(slide, '数据与后台任务', 'SQLite 持久卷与备份。\n同机调度封账、导出和注销。', 875, 326, 335);
  item(slide, '本地演示', 'Python 标准库运行单个样例档案。\n同一答卷重试返回原评分。', 875, 491, 335);
}

{
  const slide = page('账户与数据权利', '4:15–5:15  李佳雨（拟）。\n导出后台打包，可查询排队、就绪或失败，文件自申请起 24 小时有效。删除前先预览影响。删除同时移除日志困难关联，撤下含被删日志的导出，当前月重算，封账月保留数值并标记影响。注销申请起满 7 天清除，截止前可以撤回并继续使用。试点再验证登录会话、读取归属与备份恢复。');
  await asset(slide, 'ui', 'UI11_account', '账户与数据设置', 56, 126, 795, 530);
  item(slide, '导出我的数据', '就绪后下载 JSON 与 CSV。\n自申请起 24 小时有效。', 876, 145, 334);
  item(slide, '删除学习日志', '确认前预览影响。\n当月重算，封账值保留并标记。', 876, 301, 334);
  item(slide, '注销账户', '申请满 7 天清除个人记录。\n截止前可撤回并继续使用。', 876, 457, 334);
}

{
  const slide = page('试点验证、预算与 AI 复盘', '5:15–6:00  李佳雨（拟）。\n先用 5 个受邀账号核对会话隔离、备份恢复和课堂流程，再决定是否扩至 20 人。比较候选通过率、延迟和成本。5 元是共享日预算，按单次 0.10 元上限可预留 50 次。DeepSeek 协助起草，团队复核状态和事务规则，Codex 协助生成图和验证原型。\n备查  若 20 名当日活跃者各调用 3 次，按报告示例 0.088 元/次，预计 5.28 元，预算不足时走规则排程。一阶段 SRS §11 的团队自报汇总为 11,888,301 tokens、10.28 元和约 4 小时/人，口径为当时的作业制作。', true);
  item(slide, '首批 5 名受邀学习者', '核验账户隔离、备份恢复与代表性负载，再扩至最多 20 人。', 64, 162, 1135, { dark: true, detailHeight: 64 });
  rule(slide, 64, 289, 1150, '#3C6B55');
  item(slide, '模型共享预算每日 5 元', '按每次 0.10 元上限预留，对应 50 次。预算不足时使用规则排程。', 64, 322, 1135, { dark: true });
  rule(slide, 64, 451, 1150, '#3C6B55');
  item(slide, 'AI 起草与团队复核', '复核初稿中把到期视为掌握状态的设定，依据测验证据将两类状态拆开。', 64, 486, 1135, { dark: true });
}

await fs.mkdir(outDir, { recursive: true });
for (const [index, slide] of deck.slides.items.entries()) {
  const preview = await deck.export({ slide, format: 'png', scale: 1 });
  await fs.writeFile(path.join(outDir, `slide-${index + 1}.png`), new Uint8Array(await preview.arrayBuffer()));
}
const candidatePath = path.join(outDir, 'slides-candidate.pptx');
await (await PresentationFile.exportPptx(deck)).save(candidatePath);

if (!draft) {
  process.env.RUNTIME_NODE_MODULES ??= moduleDir;
  const { finalizePresentation } = await import(pathToFileURL(path.join(skillDir,
    'container_tools/artifact_tool_utils.mjs')).href);
  const deckName = '31小组_SkillPath_Assignment2_课堂展示.pptx';
  const verified = path.join(outDir, 'verified', deckName);
  await fs.mkdir(path.dirname(verified), { recursive: true });
  const result = await finalizePresentation({
    explicitTotalSlideCount: 7,
    workspaceDir: root,
    candidatePath,
    finalPath: verified,
    pythonExecutable: python,
    integrityValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_package_integrity.py'),
    layoutValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_layout_geometry.py'),
    layoutArgs: ['--expected-slide-size-emu', '12192000,6858000', '--validate-heading-fit'],
    fontPolicy: { basis: 'design', families: [font] },
    verifyArtifactToolImport: true,
    receiptPath: path.join(outDir, 'slides-validation.json'),
  });
  await fs.copyFile(verified, path.join(root, deckName));
  console.log(JSON.stringify(result));
}
