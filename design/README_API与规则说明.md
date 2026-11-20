# API契约与规则参考

这些文件支撑SRS的可实现性和可测试性，属于设计与可执行算例，不是完整应用后端。

## 调用与发布顺序

1. 后端验证会话、记录归属、AI同意与当前资料版本。
2. 计算剩余配额与预算，原子预留；把目标、允许的空闲、知识摘要、资源ID及保护任务传给候选生成器。
3. 调用模型JSON模式，解析返回内容；空响应、截断和超时均不发布。
4. 用plan_candidate.schema.json检查结构，再用业务规则检查时段、容量、依赖门禁、版本与保护任务。
5. 首次或超出授权边界的调整交用户确认；在已授权边界内的合规调整可自动发布。
6. 发布时再次验证当前基版本，以事务保存新版本、任务差异和事件编号。API没有写库工具。

月计划可按周最多分5段，每段最多60个候选任务；完整计划统一校验后一次发布。生产服务必须防止并发重复任务与预算超售。

## 文件

- curriculum.json：24个知识点、说明、前置及默认资源。
- resources.json：预审资源元数据，含文档、网课与PDF示例。偏好与困难可影响排序，模型不得编造网址。
- context_example.json：一次单日调用的脱敏设计输入。
- plan_candidate_example.json：48分钟合规候选，与报告示例一致。
- plan_candidate.schema.json：候选结构定义；Schema有效不代表业务约束合格。
- runtime_prompts.json：拟用于排程、日志、月报的提示词。
- reference_rules.py：窗口、近期证据、候选约束、阶段验收、完成率及费用的可执行参考。
- api_adapter_example.py：候选API调用示例，无写库操作。

## 运行

```text
python validation/check_reference_rules.py
python design/api_adapter_example.py design/context_example.json
```

默认dry-run只验证输入边界并输出预算说明，不向API发送请求。示例使用deepseek-flash、非思考模式、JSON对象输出；官方文档与价格核对日期2026-10-23，正式接入前再次复核。

如在自己的开发后端联调，设置环境变量DEEPSEEK_API_KEY，再为示例加--execute。不要把密钥放进前端HTML或提交文件。生产调用前还须接入账号同意、共享配额、预算事务、完整Schema校验和发布服务；这些不是该单文件示例已经完成的功能。

## 明确的限制

规则排程示例验证计划可行性。掌握度阈值与复习间隔在 `reference_rules.py` 中定义为可调整的工程参数。条件任务的前置检查点依实际测验证据解锁。本地服务另行汇总观察到的学习表现，并在满足样本条件时估计复测通过概率。[演示服务报告契约](README_演示服务.md#当前月学习证据)

reference_rule_results.json记录已执行算例；acceptance_plan.csv列出完整实现后仍需执行的系统验收。
