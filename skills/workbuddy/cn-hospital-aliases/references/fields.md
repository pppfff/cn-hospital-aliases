# 输出字段说明

## 1. 单条查询 JSON 字段 (`resolve --json`)

| 字段 | 说明 |
|---|---|
| `query` | 原始输入名称 |
| `status` | `matched`（精确匹配）/ `ambiguous`（多机构同名）/ `suggested`（模糊候选）/ `unmatched`（未匹配） |
| `institution` | 仅 `matched` 时非空，含 `id`、`name`（备案原文）、`province`、`city`、`status`、`filing_number`、`filing_status`、`english_name` |
| `matched_alias` | 仅 `matched` 时非空，含 `name`、`kind`、`grade`（A/B/C）、`campus`（院区标签或 `null`） |
| `candidates` | `ambiguous` 或 `suggested` 时的候选列表，含机构摘要、命中名称与相似度 `score` |
| `data_version` | 本次查询所用的语义化数据版本（用于审计追溯） |

## 2. 批量输出追加列 (`batch`)

原始列全部保留，按顺序追加以下 9 列：

| 列名 | 含义 |
|---|---|
| `cnh_status` | `matched` / `ambiguous` / `suggested` / `unmatched` |
| `cnh_id` | 项目唯一机构 ID（如 `CNH-51-0011`），仅 `matched` 时填写 |
| `cnh_name` | 官方备案名称原文，仅 `matched` 时填写 |
| `cnh_filing_number` | 药物临床试验机构备案号，仅 `matched` 时填写 |
| `cnh_campus` | 命中的院区标签（若命中 `kind=campus` 别名） |
| `cnh_matched_alias` | 实际命中的标准名或别名 |
| `cnh_grade` | 证据等级：`A` / `B` / `C` |
| `cnh_candidates` | 歧义或模糊候选摘要（供人工核对，不自动填 ID） |
| `cnh_data_version` | 数据版本号 |
