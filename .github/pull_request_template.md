## 变更内容

- [ ] 数据更新（`data/institutions/`、`data/known_ambiguities.yaml`）
- [ ] 核心库 / 工具变更（`src/`、`tools/`）
- [ ] Web 服务 / WorkBuddy 技能 / 文档变更

## 核查清单

- [ ] A/B 级别名均附有可访问证据链接；C 级别名由维护者确认
- [ ] 已运行 `python tools/validate.py` 且 0 错误
- [ ] 如引入跨机构同名，已核实并登记在 `data/known_ambiguities.yaml`
- [ ] 已运行 `pytest -q` 全部通过

关联 Issue：Closes #
