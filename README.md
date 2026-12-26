# CAIL 2026 合同审查复赛

本仓库维护官方确认总分 **42.606** 的参赛方法。流程使用自部署 DeepSeek 生成候选，结合合同内的证据复核和确定性规则，输出段落级定位与修订。运行时使用 Python 3.11 标准库。

| 官方评测 | 总分 | 定位 | 修订 | 合同数 |
| --- | ---: | ---: | ---: | ---: |
| 最终版本 | **42.606** | 61.4912 | 23.7208 | 45 |
| 进入最终修订流程前的草稿 | 36.8392 | 53.1063 | 20.5721 | 45 |

[历史成绩表](data/scores.csv) 收录 8 次已确认的关键成绩及分类指标。相邻行可能包含多项改动，分差只表示两个提交版本的整体差异。仓库只提供最终版本的实现。

## 先用合成样例运行

在仓库根目录执行以下命令。前两条会为一份自编的买卖合同生成示例草稿并重放修订流程，第三条运行离线测试。这些操作无需模型、密钥或比赛数据。

```bash
python -m examples.make_draft
python -m cail_review --input examples/demo.jsonl --draft output/example-draft.zip --output output/example-result.zip
python -m unittest discover -s tests -v
```

示例草稿把第 3 段的“生校”改为“生效”。输出 ZIP 根目录包含 `localization_predictions.jsonl` 与 `revision_predictions.jsonl`。程序拒绝覆盖现有文件，重复运行请改用新的输出路径或复用已生成的草稿。

## 从原始合同运行

每行是一份 UTF-8 JSON 对象，包含唯一的 `contract_id`、审查方 `review_party` 和带编号段落的 `context`。段号应为不重复的非负整数。格式见 [示例合同](examples/demo.jsonl)。

在进程环境中设置以下变量。服务须支持 OpenAI 兼容的 Chat Completions 和 JSON 对象响应。

| 变量 | 用途 |
| --- | --- |
| `SELF_DEEPSEEK_BASE_URL` | 自部署服务的 API 根路径，包含服务要求的版本前缀。也可填写以 `/chat/completions` 结尾的完整路径 |
| `SELF_DEEPSEEK_API_KEY` | 访问密钥 |
| `SELF_DEEPSEEK_MODEL` | 可选，默认模型标识为 `deepseek-ai/DeepSeek-V4.1-Flash-1017` |

```bash
python -m cail_review --input examples/demo.jsonl --save-draft output/model-draft.zip --output output/model-result.zip --workers 1
```

换用自己的数据时，将 `--input` 改为本地 JSONL 路径。模型流程会将合同内容发往配置的服务，每份合同需要多轮请求。请仅在获准处理这些数据的可信服务中使用，优先使用 HTTPS。`--workers` 控制并发合同数，默认为 1。

使用 `--draft` 读取同一批合同的草稿时，整个流程离线运行。请保留输入文件的原始顺序。草稿和结果都可能包含合同内容，应存放在私有目录。程序只生成文件，没有自动提交功能。

## 参赛流程

1. [全文审查与分通道复核](cail_review/generation.py) 同时处理错别字、内容不一致、要素缺失和立场风险。先把模型引用的片段锚定到原段，再合并通过复核的改动。
2. [证据核验](cail_review/evidence.py) 比较合同中的同一主体、标的、金额和履约义务。关键字段通过独立提取、反查或重复判断后才写入。账户、通知、开票信息、编号层级与身份字段在草稿阶段交叉检查。
3. [最终修订](cail_review/pipeline.py) 按依赖顺序处理表单、期限、违约责任、立场、联动费用和条款引用。两份轻量模型参数用于期限位置与局部修订判断。按特征摘要查表，无需训练数据。
4. [校验](cail_review/schema.py) 检查段号、原文、问题分组、修订类型并集和立场修订覆盖。[打包](cail_review/archive.py) 固定成员顺序和时间戳，便于比对重放结果。

维护时从 `generation.draft` 和 `pipeline.finish` 两个入口开始。底层检测器位于 `base/`，专项核验在 `checks/`，规则应用和跨段修订在 `rules/` 与 `extras/`。

## 复现范围

整理时用本地留存的 36.8392 分草稿与对应原始输入重放最终修订，45 份合同的预测逐条相同。共输出 1,542 行定位、1,144 行修订，整个 ZIP 与官方确认的最终提交逐字节一致。

| 私有文件 | SHA-256 |
| --- | --- |
| 36.8392 分草稿 | `df8bc30f1c1a66aeb8fcf49c106848b8fac59337317b6d4bc1b3b626b91e1700` |
| 42.606 分结果 | `d868ede7c5e76137c990a3c65390565ac5f5cf1f7e819facdf5bef23ef0207b9` |

从原始合同生成草稿的入口整合了比赛期间分批执行的步骤，未保留历史模型响应和缓存。该入口已用合成合同连接自部署模型测试。模型版本、推理后端和采样结果会影响新草稿，重新推理不保证获得相同分数。跨环境比对时，压缩库差异也可能影响 ZIP 的字节，建议同时比较解压后的 JSONL。

仓库不分发比赛合同、预测包、原始回执、推理日志和访问配置。第三方字音资源的来源及许可见 [第三方说明](third_party/README.md)。
