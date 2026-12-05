# 数据格式说明

## 1. 源文件：每机构一份 YAML

路径：`data/institutions/<2位GB/T 2260省码>/<ID>.yaml`，完整 JSON Schema 见 [schema/institution.schema.json](../schema/institution.schema.json)。

```yaml
id: CNH-43-0017
name: 中南大学湘雅二医院
province: 湖南省
city: 长沙市
status: active                # active | inactive | merged
filings:
  - type: drug                # drug | device (预留)
    number: 药临床机构备字2020000438
    status: filed             # filed | cancelled
    cfdi_company_id: 19D376DCC0A803332EF941E3D98754C0
    first_seen: "2026-09-05"
    last_seen: "2026-09-05"
    source_url: https://beian.cfdi.org.cn/...
english_name: The Second Xiangya Hospital of Central South University
identifiers:
  legacy_v04: cnha-cfdi-19d376dcc0a803332ef941e3d98754c0
  ror: https://ror.org/...
  uscc: ""
aliases:
  - name: 湘雅二院
    kind: short_name
    grade: C
    reviewed_by: pppfff
    reviewed_at: "2026-12-05"
  - name: 湘雅医院
    status: rejected
    reason: 指向中南大学湘雅医院（CNH-43-0005）
related:
  - id: CNH-45-0055
    relation: branch
```

## 2. 辅助文件

- `data/id_ledger.csv`：主键分配台账（`id,cfdi_company_id,assigned_at,retired_at,note`），只追加不修改。
- `data/known_ambiguities.yaml`：已核实的跨机构同名登记表。
- `data/sources/cfdi/latest.csv`：最新一次 CFDI 公开列表快照（不含联系人与电话）。

## 3. Release 分发产物（构建自动生成，不入 Git）

- `cnh-data-<ver>.json.gz`：核心库与 WorkBuddy 技能共用的紧凑 JSON（仅含 `approved` 别名）。
- `cnh-institutions-<ver>.csv` / `cnh-aliases-<ver>.csv`：UTF-8 BOM CSV。
- `cnh-<ver>.sqlite`：包含 `meta`、`institutions`、`filings`、`aliases`、`related` 5 张表及规范化索引。
- `cnh-workbuddy-skill-<ver>.zip`：可直接解压到 `~/.workbuddy/skills/` 的离线技能包。
