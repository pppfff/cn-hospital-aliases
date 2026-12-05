# 收录规范与分级政策

## 1. 机构基准

- **唯一身份锚点**：NMPA/CFDI 药物临床试验机构备案公开列表（v1.0 收录药物备案机构；schema 已预留 `type: device`，v1.1 并入医疗器械备案机构）。
- **逐字保留主名称**：`name` 字段必须与最新 CFDI 快照中的机构名称逐字一致（包括括号、顿号与并列文字）。
- **主键稳定性**：`CNH-<省码2位>-<4位序号>` 一经分配永不复用。机构取消备案时标记 `status: inactive` 与 `filings[].status: cancelled`，绝不删除记录。机构跨省迁移时 ID 保持不变。

## 2. 别名类型 (`kind`)

| 类型 | 含义 | 示例 |
|---|---|---|
| `official_variant` | 官方去掉括号/副名后的简明全称 | 四川大学华西医院 |
| `parallel_name` | 同一机构并列挂牌名称 | 黑龙江省肿瘤医院、安徽省立医院 |
| `short_name` | 通用简称、口语俗称或英文缩写 | 华西医院、湘雅二院、PUMCH、SYSUCC |
| `historical` | 历史曾用名（可选 `valid_from` / `valid_to`） | 广慈医院、华西医科大学附属第一医院 |
| `campus` | 同法人下的院区名称（必填 `campus` 标签） | 北京协和医院西单院区 (`campus: 西单院区`) |
| `english` | 官方英文名（每家机构最多 1 条，与顶层 `english_name` 一致） | Peking Union Medical College Hospital |
| `english_variant` | 常见英文变体（如 ClinicalTrials.gov 写法） | West China Hospital, Sichuan University |

## 3. 证据等级 (`grade`)

| 等级 | 来源定义 | 必填校验字段 |
|---|---|---|
| **A** | 官方来源：CFDI 备案信息、医院官网、卫健委/政府批复、医院官方院史或年报 | `evidence`（≥1 条 URL + 访问日期） |
| **B** | 公开可查证：官方认证公众号、主流媒体、学术论文署名、ClinicalTrials.gov/FCDO 等公开名单 | `evidence`（≥1 条 URL + 访问日期） |
| **C** | 行业通用口语：中国临床试验同行高频简称，但未必出现在官方文件中 | `reviewed_by` + `reviewed_at` |

- 三档等级均参与精确匹配，并在结果中明确标出 `grade`。
- `status: proposed`（待审候选）与 `status: rejected`（已否决名称）均**不进入**匹配索引。

## 4. 院区与分院规则

1. **院区（不单独备案）**：作为 `kind: campus` 别名挂载到所属备案机构，返回结果中同时给出机构 ID 和 `campus` 标签。
2. **独立备案分院 / 托管医院**：如“瑞金医院卢湾分院”“瑞金医院海南医院”“医科院肿瘤医院深圳医院”等各自拥有独立 CFDI 备案号，**保持为独立机构**，仅在 `related` 字段中以 `branch` / `managed` / `formerly_part_of` 关联，绝不合并。

## 5. 歧义与拒收原则

- **严禁跨机构静默抢占**：如果一条别名规范化后同时命中多家机构，CI 会报错阻断，除非维护者核实为合法同名并显式登记在 `data/known_ambiguities.yaml`（如“协和医院”同时指向北京协和、武汉协和、福建协和）。查询时返回 `ambiguous` 与全部候选。
- **严禁别名撞车他院正式名称**：任何机构的别名不得与另一家机构的备案正式名称（`name`）相同，CI 强制报错。
- **拒收项**：单独的学院/研究所/科室/实验室名（除非与医院一体化官方挂牌并经审核）、互联网医院后缀单独拆出、过于宽泛无指向性的称谓（如单独的“一院”“省医”“肿瘤医院”）。
