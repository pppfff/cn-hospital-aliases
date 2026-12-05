# Changelog

## 1.0.0 — Unreleased

精简重构为 v1.0 正式架构：

- **数据重构**：由单提交混合产物精简为每机构一份 YAML（`data/institutions/<省码>/<ID>.yaml`），引入永不复用的短稳定主键 `CNH-<省码2位>-<4位序号>` 与台账 `data/id_ledger.csv`；旧 v0.4 探索性大文件归档至 `v0.4.0-archive`。
- **分级证据体系**：支持 A（官方）/ B（公开可查证）/ C（维护者确认的行业口语）三档分级，支持 `campus` 院区标签与 `related` 关联关系。
- **零依赖核心库 & CLI**：新增繁简转换（OpenCC `TSCharacters.txt`）、三档匹配状态（`matched`/`ambiguous`/`suggested`/`unmatched`）、纯标准库 Excel (`.xlsx`) / CSV 批量读写及 `cnh` 命令行。
- **Web 服务与 API**：新增基于 FastAPI + Jinja2 的轻量化查询、机构详情页、内存批量归一、REST API（`/v1/*`）与反馈转 Issue 表单，配套 Docker Compose + Caddy + systemd CFDI 月度同步。
- **WorkBuddy 技能**：新增可离线运行的 WorkBuddy 技能及自动打包脚本（< 200 KB）。
- **自动化流水线**：CI 校验（含跨机构同名强制登记）、自动发版（JSON/CSV/SQLite/wheel/技能包）、自动部署与 Issue-to-PR。

## 0.4.0-archive — 2026-09-06

- 首版基于 2026-09-05 CFDI 快照（2,039 家备案机构）的 alpha 探索版本，已归档至 `v0.4.0-archive` tag 与对应 Release 附件。
