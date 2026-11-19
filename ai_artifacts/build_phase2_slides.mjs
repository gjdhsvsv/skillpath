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
  const slide = page(null, '0:00–0:30  梁瀚文（拟）。\nSkillPath 面向自学 Python 的学生。第一阶段验证规则，本阶段用架构、状态图和接口解释规则怎样落地。介绍接下来会讲状态、计划发布与数据权利。', true);
  label(slide, '系统分析与设计  Assignment 2', 64, 100, 550, 35, { size: 21, color: leaf });
  label(slide, 'SkillPath', 64, 170, 520, 106, { size: 76, bold: true, color: '#FFFFFF' });
  label(slide, '第二阶段系统设计', 68, 286, 495, 62, { size: 42, bold: true, color: '#FFFFFF' });
  label(slide, 'Python 基础学习计划、测验与复习', 70, 366, 450, 72, { size: 25, color: '#F2F5EE' });
  rule(slide, 70, 515, 365, '#3C6B55');
  label(slide, '第31组  梁瀚文  李佳雨', 70, 540, 460, 44, { size: 25, color: leaf });
  await asset(slide, 'ui', 'UI02_today', 'SkillPath 今日首页', 570, 95, 650, 510);
}

{
  const slide = page('一阶段反馈怎样进入设计', '0:30–1:15  梁瀚文（拟）。\n老师认可规则可验证，希望澄清账号生命周期、用状态机替代长段文字。说明怎么找到「账户与数据」，以及路径图为何要同时给颜色、状态名称和证据依据。');
  item(slide, '账户操作有了独立入口', '导出、删日志、管理同意和申请注销集中在账户与数据页面。', 64, 146, 390);
  rule(slide, 64, 287, 365);
  item(slide, '掌握状态改用状态机', '路径界面把颜色、状态文字、题量和证据日期放在一起。', 64, 314, 390);
  rule(slide, 64, 456, 365);
  item(slide, '沿用24个 Python 知识点', '复用原课程目录、前置依赖和预审资源。', 64, 480, 390);
  await asset(slide, 'ui', 'UI03_path', '知识路径和状态证据', 470, 136, 746, 502);
}

{
  const slide = page('首次满分仍是学习中', '1:15–2:15  梁瀚文（拟）。\n同日三题仅形成一个日期的证据。举例第1天满分，第2天2/3，合计才是83.3%并达到门槛。指出图中时钟事件和新测验证据是两类输入。证据窗口按日期折叠。参考 Dunlosky 等人 2013，https://pubmed.ncbi.nlm.nih.gov/26173288/');
  await asset(slide, 'models', 'G05_mastery_state', '知识点状态机', 60, 130, 796, 523);
  item(slide, '第1天  3/3', '学习中，仍需第二个证据日。', 888, 154, 325);
  item(slide, '第2天  2/3', '5/6（83.3%），达到掌握门槛。', 888, 311, 325);
  item(slide, '到达复习日期', '显示到期复习，分数仍为 83.3%。', 888, 468, 325);
}

{
  const slide = page('计划发布经过确定性校验', '2:15–3:10  梁瀚文（拟）。\n按图指出提议、校验与发布三步。模型和常驻规则排程器输出同样的候选结构。解释版本冲突为何要重算，以及首发为何要确认。换李佳雨。参考 DeepSeek JSON Output，https://api-docs.deepseek.com/guides/json_mode/');
  await asset(slide, 'models', 'G08_plan_sequence', '计划生成、校验及发布顺序', 65, 126, 785, 537);
  item(slide, '候选来源', '模型提议或规则排程。两种候选使用相同约束。', 880, 151, 329);
  item(slide, '发布前', '验证时间、80%负荷、前置、资源与版本。', 880, 310, 329);
  item(slide, '发布时', '复核计划基版本。\n保护已开始、历史与锁定任务。', 880, 469, 329);
}

{
  const slide = page('目标部署与本地演示', '3:10–4:15  李佳雨（拟）。\n目标是模块化单体，后台任务与 HTTP 读写分开。指出领域库、Redis 和模型 API。说明为何课程演示用 Python 和 SQLite，怎样从新界面联调 API。参考 C4 Model，https://c4model.com/diagrams');
  await asset(slide, 'models', 'G03_deployment', '部署目标与本地演示拓扑', 62, 124, 780, 530);
  item(slide, '目标部署', 'React、FastAPI、PostgreSQL。\nWorker 执行长任务。', 875, 158, 335);
  item(slide, '本地演示', 'HTML 与 Python 同源。\nSQLite 保存演示数据。', 875, 326, 335);
  item(slide, '模型边界', '服务端请求模型。\n应用负责执行写操作。', 875, 491, 335);
}

{
  const slide = page('账户与数据操作可追溯', '4:15–5:15  李佳雨（拟）。\n指向三个入口。导出保护归属。删除日志会移除关联困难标签和更新当前月统计，成绩保持。账号注销设置7天冷静期和撤回，期满执行级联。目标部署的跨账户、备份处理待 Part III 验证。');
  await asset(slide, 'ui', 'UI11_account', '账户与数据设置', 56, 126, 795, 530);
  item(slide, '导出我的数据', '提交导出并领取 JSON 与 CSV。', 876, 145, 334);
  item(slide, '删除学习日志', '撤销标签，重算当月日志统计。', 876, 301, 334);
  item(slide, '注销账户', '7天内可撤销。\n期满清除个人记录与测验证据。', 876, 457, 334);
}

{
  const slide = page('第三阶段验证什么', '5:15–6:00  李佳雨（拟）。\n明确第三阶段要比较可行性、成本和理解度，不能从原型推断学习效果。收束时回到两条反馈：账户管理可演示，掌握规则可从图与证据复算。', true);
  item(slide, '50组计划', '记录首轮通过率、失败规则与调用成本。\n低于60%时重新评估模型角色。', 64, 162, 1135, { dark: true, detailHeight: 64 });
  rule(slide, 64, 289, 1150, '#3C6B55');
  item(slide, '24个知识点', '逐项复核至少6道不同的预审题，并验证低覆盖提示。', 64, 322, 1135, { dark: true });
  rule(slide, 64, 451, 1150, '#3C6B55');
  item(slide, '5名学习者', '观察首次满分的状态解释、日历切换和计划调整确认。', 64, 486, 1135, { dark: true });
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
