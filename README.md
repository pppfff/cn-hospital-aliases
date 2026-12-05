# cn-hospital-aliases（中国医院别名数据库）

> 面向中国临床试验同行的开源医院名称与别名标准化数据库。以 **NMPA/CFDI 药物临床试验机构备案公开列表** 为唯一身份锚点，将口语简称、官方变体、并列挂牌名、曾用名、院区名与英文名映射至标准备案机构。

[English README](README.en.md) · [收录规范](docs/policy.md) · [数据格式](docs/schema.md) · [API 说明](docs/api.md) · [部署指南](docs/deploy.md)

## 这是什么 / 不是什么

- **是什么**：一个可审计、零运行依赖的医院名称归一库与开放数据集，提供统一的核心匹配引擎，同时驱动 **Python 库 / CLI**、**Web 网页与 REST API** 和 **WorkBuddy 技能**，四处结果完全一致。
- **不是什么**：**不构成实时临床试验资质认定**，不按试验量排名。签约、伦理递交及监管申报前，请以 [CFDI 官方备案系统](https://beian.cfdi.org.cn/CTMDS/apps/pub/drugPublic1.jsp) 实时信息为准。

## 30 秒上手

### 1. Python 库与命令行（零依赖）

```bash
pip install cn-hospital-aliases

# 单条查询
cnh resolve "华西医院"
cnh resolve "北京协和医院" --json
cnh resolve "协和医院" --province 湖北

# 批量处理中心列表（支持 .xlsx / .csv，保留原始列）
cnh batch sites.xlsx sites_standardized.xlsx

# 查看机构详情与数据集版本
cnh show CNH-51-0011
cnh info
```

```python
from cn_hospital_aliases import Registry

reg = Registry.load_default()
res = reg.resolve("华西医院")
print(res.status, res.institution.id, res.institution.name, res.matched_alias.grade)
# matched CNH-51-0011 四川大学华西医院（四川省国际医院） A
```

### 2. WorkBuddy 技能（离线可用）

从 [GitHub Releases](https://github.com/pppfff/cn-hospital-aliases/releases) 下载 `cnh-workbuddy-skill-<version>.zip`，解压至 `~/.workbuddy/skills/` 即可生效：

- 内置压缩离线数据包（< 200 KB）与零依赖 Python 脚本，可直接处理本机 Excel/CSV，无需上传敏感中心列表。
- 支持 `--online` 参数可选查询线上服务，网络不可用时自动回退至离线数据。

### 3. 数据文件直接下载

每次发版自动在 [GitHub Releases](https://github.com/pppfff/cn-hospital-aliases/releases) 附带：

- `cnh-data-<version>.json.gz`：完整结构化 JSON
- `cnh-institutions-<version>.csv` / `cnh-aliases-<version>.csv`：UTF-8 BOM，Excel 可直接打开
- `cnh-<version>.sqlite`：关系型 SQLite，供 SQL 分析使用

## 匹配状态与证据分级

### 匹配状态（绝不盲猜）

| 状态 | 含义 | 是否填入标准 ID |
|---|---|---|
| `matched` | 唯一精确命中（仅保守规范化：全半角、大小写、繁简、标点空格、英文句首 `The`） | 是 |
| `ambiguous` | 跨机构同名，返回全部候选；补充省/市可消歧 | 否 |
| `suggested` | 未精确命中，返回二元组倒排 + 相似度前 5 候选（或存在地区冲突） | 否 |
| `unmatched` | 无匹配结果 | 否 |

### 证据分级（A / B / C）

| 等级 | 来源标准 | 校验要求 |
|---|---|---|
| **A** | 官方来源（CFDI 备案、医院官网、卫健委/政府文件、官方院史） | 至少 1 条可访问证据链接 |
| **B** | 公开可查证（官方公众号、主流媒体、论文署名、ClinicalTrials.gov） | 至少 1 条可访问证据链接 |
| **C** | 行业通用口语简称（临床试验同行高频简称） | 至少 1 名维护者人工确认 |

三档等级均参与精确匹配，并在结果中显式标注等级。未经确认的候选（`proposed`）与已否决名称（`rejected`）绝不进入匹配索引。

## 数据范围与更新

- **基准范围（v1.0）**：NMPA/CFDI 药物临床试验备案机构（当前 **2,039** 家；schema 已预留 `filing_type: device`，v1.1 并入医疗器械备案机构）。
- **主键设计**：`CNH-<省码2位>-<4位序号>`（永不复用），CFDI 内部 ID、备案号、ROR、USCC 及 v0.4 旧 ID 均保留在 `filings` / `identifiers` 中。
- **院区与分院**：同法人下的院区作为 `kind: campus` 别名挂到所属备案机构；独立备案分院/托管医院保持独立，通过 `related` 关联。
- **持续更新**：每月自动同步 CFDI 公开列表并提交差异 PR；合并数据 PR 后自动递增修订号、发版、更新 PyPI / 技能包并部署线上服务。

## 如何贡献

- **不熟悉 GitHub**：直接通过网页「建议别名 / 报错」表单提交，系统会自动生成 GitHub Issue。
- **GitHub 用户**：使用 [建议新增医院别名](https://github.com/pppfff/cn-hospital-aliases/issues/new?template=alias.yml) 或 [数据报错](https://github.com/pppfff/cn-hospital-aliases/issues/new?template=correction.yml) 模板，或直接修改 `data/institutions/<省码>/<ID>.yaml` 提交 PR。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 版本与引用

采用语义化版本（主/次版本对应 schema 或 API 变更，修订号对应数据更新），方便临床数据归档追溯。引用格式见 [CITATION.cff](CITATION.cff)。

## 许可证

- 代码：[MIT License](LICENSE)
- 数据集：[CC BY 4.0](DATA_LICENSE.md)（其中繁简字符映射表生成自 OpenCC `TSCharacters.txt`，采用 Apache-2.0 许可）
