# 维护者操作手册 (SOP)

## 1. 审核 Top 300 冷启动候选别名

1. 在 Excel / Numbers 中打开 `data/review/proposed-batch1.xlsx`（以及 batch2 / batch3）。
2. 在 `decision` 列填写：
   - `Y`：按 `suggested_grade` 批准（可写 `Y:A` / `Y:B` / `Y:C` 指定等级）
   - `N`：否决（写入 `status: rejected`，防止重复推荐）
   - 直接输入修正后的名称：按修正文本批准
   - 留空：暂不处理
3. 回写 YAML 并校验：

```bash
.venv/bin/python tools/apply_review.py data/review/proposed-batch1.xlsx --reviewer pppfff
.venv/bin/python tools/validate.py
.venv/bin/python tools/build.py
.venv/bin/pytest -q
```

4. 若 `validate.py` 提示新增跨机构同名，请核实后加入 `data/known_ambiguities.yaml`，然后提交 PR 合并到 `main`。

## 2. 处理日常同行反馈（Issue -> 自动 PR）

1. 检查带有 `alias-proposal` 或 `from-web` 标签的新 Issue。
2. 核实目标机构与证据链接；如需调整等级或拼写，直接在 Issue 正文中编辑对应小节。
3. 为该 Issue 添加 `approved` 标签，`issue-to-pr.yml` 会自动修改对应 YAML、运行校验并开启 PR。
4. 审阅 PR 中的数据变更摘要评论并合并，合并后 `release.yml` 会自动递增修订号、发版并部署到 Lighthouse。

## 3. 审核月度 CFDI 同步 PR

每月 1 日自动生成的 `chore(data): CFDI 备案同步` PR 包含：
- 新增备案机构（已自动分配 `CNH-XX-XXXX` 并写入 `id_ledger.csv`）
- 更名机构（旧名已自动转为 `kind: historical` A 级别名）
- 对缺失记录核查采集完整性和撤销依据。仅凭缺失不得批准改为 `cancelled`。依据不足则保留上次状态并单列待核，复核通过后再合并。

## 4. 发放批量接口 API Key

```bash
.venv/bin/python tools/gen_api_key.py
```

将明文 Key 发给申请方（仅展示一次），将生成的 SHA-256 哈希追加至 Lighthouse 服务器 `/opt/cn-hospital-aliases/.env` 的 `CNH_API_KEY_HASHES` 中并重启 `app` 容器。

## 5. 发布次版本 / 主版本（schema 或 API 变更）

修订号（如 `1.0.0 -> 1.0.1`）由 `release.yml` 在数据 PR 合并后自动递增。需要发布 `1.1.0`（例如并入器械备案机构）时，在 PR 中手动修改 `src/cn_hospital_aliases/__init__.py` 的 `__version__`，合并后发版流水线会自动识别并发布该版本号。
