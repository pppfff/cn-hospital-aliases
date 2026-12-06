---
name: cn-hospital-aliases
description: 中国医院与临床试验研究中心名称标准化技能。当用户需要将医院简称、俗称、曾用名、英文名或院区名归一为 NMPA/CFDI 药物临床试验备案机构标准名称和备案号，清洗或核对临床试验中心列表、立项表、SIV/SSU 表格、ClinicalTrials.gov/CDE 中心名称，或询问"XX 是哪家医院""XX 医院的备案号是多少""帮我把这份 Excel 里的医院名标准化"时自动触发。支持单条查询与本地 Excel/CSV 批量处理。
---

# 中国医院别名归一技能 (cn-hospital-aliases)

基于 NMPA/CFDI 药物临床试验机构备案底表与分级审核别名库，零依赖本地运行，支持单条查询和 Excel/CSV 批量处理。

## 适用边界

- **适用**：医院简称/俗称/曾用名/英文名/院区名标准化、查询药物临床试验备案号、批量清洗中心列表（`.xlsx` / `.csv`）。
- **不适用**：判定机构当前是否具备某一特定专业（如肿瘤、Ⅰ期）的实时临床试验资质；合同签约或伦理递交前须以 CFDI 官方公示系统为准。

## 执行步骤

> 提示：在 Windows 环境下建议先设置 `PYTHONUTF8=1` 或确保终端使用 UTF-8 编码。以下路径均相对于本技能根目录。

### 1. 单条医院名称查询

```bash
python scripts/cnh.py resolve "<医院名称>" [--province "<省份>"] [--city "<城市>"] --json
```

如需优先尝试联网查询最新线上数据（失败时自动回退到本地内置离线数据）：

```bash
python scripts/cnh.py resolve "<医院名称>" --online --json
```

### 2. 批量清洗 Excel / CSV 中心列表

```bash
python scripts/cnh.py batch "<输入文件.xlsx或.csv>" "<输出文件.xlsx或.csv>" [--column "<医院名称列名>"] [--province-column "<省份列>"] [--city-column "<城市列>"] --json
```

- 常见中英文列名（`中心名称`、`机构名称`、`医院名称`、`site_name`、`facility_name`、`hospital_name` 等）会自动识别。
- 输出文件保留所有原始列，并在末尾追加 `cnh_*` 标准字段；输出 `.xlsx` 时会自动附加「汇总统计」工作表。

### 3. 查看机构详情或本地数据版本

```bash
python scripts/cnh.py show <CNH-XX-XXXX> --json
python scripts/cnh.py info
```

## 结果解读规范（必须遵守）

向用户汇报结果时，严格遵循以下四档状态，**禁止猜测或编造未命中的机构 ID**：

1. **`matched`（精确匹配）**
   - 可直接使用 `institution.name`、`institution.id` 和 `institution.filing_number`。
   - **必须同时说明** `matched_alias.grade`（证据等级 A/B/C）、`data_version`（数据版本）；若 `matched_alias.campus` 非空，须注明命中院区；若 `institution.filing_status == "cancelled"`，须提醒备案已取消。
2. **`ambiguous`（存在歧义）**
   - 列出 `candidates` 中的全部候选机构及所在省市，请用户补充省、市或院区信息，**不要替用户挑选第一条**。
3. **`suggested`（模糊候选）**
   - 明确告知用户「未精确命中，以下仅作相似参考」，**不要将其当作已确认标准 ID 写入正式业务表格**。
4. **`unmatched`（未匹配）**
   - 如实告知暂未收录，建议用户核对名称拼写，或确认该医院是否属于药物临床试验备案机构。

## 注意事项与参考文档

- 批量处理时**绝不覆盖或修改用户的原始名称列**，始终另存为新文件并保留原列。
- 详细输出字段定义请读取 `references/fields.md`。
- 证据分级（A/B/C）与院区/分院规则请读取 `references/policy.md`。
