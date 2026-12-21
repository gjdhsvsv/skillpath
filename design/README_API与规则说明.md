# API契约与规则参考

这些文件提供候选契约、确定性规则和离线模型响应校验。课程试点的模型计量、跨账号会话和部署边界见第二阶段设计报告。

## 调用与发布顺序

1. 按会话读取本人的目标、时段、证据和受保护任务，记录计划基版本、资料版本与排程修订。
2. 编排层核对模型用途同意与缓存版本。新请求在调用前原子预留账号配额与全组预算。未授权、额度不足或服务故障时使用规则候选。
3. 模型 JSON 候选先检查返回状态和 JSON 对象，再按 `plan_candidate.schema.json` 校验结构。空白、截断、格式不符和业务拒绝分别记录。
4. 模型与规则候选共用 `validate_candidate`，检查时段、负荷、资源、重叠、前置门禁、版本与保护任务。规则生成器按优先级选择最早可容纳区间。
5. 首次和超出授权边界的调整交用户确认。发布事务再核对基版本、资料版本、排程修订和保护任务，只在匹配时保存新版本、任务差异与来源。版本冲突由当前状态重新预览。

月计划可分最多 5 段，每段最多 60 个候选任务。合并后重验跨段依赖、负荷与重叠，完整计划一次发布。试点计划请求整轮上限为 20 秒，最多两次修复。每次出站均进入账号限流和预算预留，无法得到合规候选时执行规则排程。规则校验也失败时保留现行计划。

## 文件

- curriculum.json：24个知识点、说明、前置及默认资源。
- resources.json：预审资源元数据，含文档、网课与PDF示例。偏好与困难可影响排序，模型不得编造网址。
- context_example.json：一次单日调用的脱敏设计输入。
- plan_candidate_example.json：48分钟合规候选，与报告示例一致。
- plan_candidate.schema.json：候选的 Draft 2020-12 结构契约。
- runtime_prompts.json：拟用于排程、日志、月报的提示词。
- reference_rules.py：窗口、近期证据、候选约束、阶段验收、完成率及费用的可执行参考。
- api_adapter_example.py：支持 dry-run、离线响应校验及显式模型调用的候选适配样例。

## 本地验证

```powershell
py -3 validation/check_reference_rules.py
py -3 validation/check_demo_api.py
py -3 design/api_adapter_example.py design/context_example.json
```

默认 dry-run 使用标准库离线检查上下文长度，并按 Part I 的历史样例费率估算。HTTP 测试覆盖固定时钟下的并发计分、不同答案冲突、双确认发布和保护范围变化。

如需运行候选结构测试，可在开发环境中安装可选依赖：

```powershell
py -3 -m pip install "jsonschema>=4.18,<5"
py -3 validation/check_candidate_adapter.py
```

`--validate-response <文件>` 可检查已保存的 Chat Completions 响应。响应含一个 `choices` 项，正常结束时 `finish_reason` 为 `stop`，`message.content` 为候选 JSON 文本。离线模式返回结果阶段、原因和校验项。DeepSeek 联调使用独立的 `--execute` 模式。其计费预估仍以历史样例计算，试点的实际预算门禁由编排层执行。[DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode/) · [结构验证规范](https://json-schema.org/draft/2020-12/json-schema-validation)

## 明确的限制

规则排程示例验证计划可行性。掌握度阈值与复习间隔在 `reference_rules.py` 中定义为可调整的工程参数。条件任务的前置检查点依实际测验证据解锁。本地服务另行汇总观察到的学习表现，并在满足样本条件时估计复测通过概率。[演示服务报告契约](README_演示服务.md#当前月学习证据)

reference_rule_results.json记录已执行算例；acceptance_plan.csv列出完整实现后仍需执行的系统验收。
