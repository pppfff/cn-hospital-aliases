# 贡献指南

欢迎中国临床试验同行共同维护这份医院别名数据库！

## 方式一：网页表单（无需 GitHub 账号）

直接访问在线服务的 **「建议别名 / 报错」** 页面填写表单，系统会自动在本仓库创建结构化 Issue。

## 方式二：GitHub Issue Form（推荐）

- 新增简称、院区、曾用名或英文名：使用 [建议新增医院别名](https://github.com/pppfff/cn-hospital-aliases/issues/new?template=alias.yml) 模板。
- 报告指错、重名或拆分问题：使用 [数据报错](https://github.com/pppfff/cn-hospital-aliases/issues/new?template=correction.yml) 模板。

维护者核实并打上 `approved` 标签后，GitHub Actions 会自动生成 PR 并完成校验与发版。

## 方式三：直接提交 Pull Request

1. 找到目标机构文件 `data/institutions/<省码>/<ID>.yaml`。
2. 在 `aliases` 下追加条目（字段规则见 [docs/schema.md](docs/schema.md) 与 [docs/policy.md](docs/policy.md)）：
   - **A 级 / B 级**：必须提供可访问的 `evidence` URL 与 `accessed` 日期。
   - **C 级**：仅提交口语简称时可先标 `status: proposed`，或由维护者在 PR 中确认并填写 `reviewed_by`、`reviewed_at`。
3. 本地运行校验与测试：

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python tools/validate.py
.venv/bin/python tools/build.py
.venv/bin/pytest -q
.venv/bin/ruff check .
```

> 若新增别名造成跨机构同名（如“协和医院”），`validate.py` 会报错提示；请确认该同名确实合法后再在 `data/known_ambiguities.yaml` 中登记。
