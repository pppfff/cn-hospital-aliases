# REST API 使用说明

在线交互式 OpenAPI 文档位于 `/docs`。所有 JSON 字段统一采用英文 `snake_case`。

## 鉴权与限流

| 端点 | 鉴权 | 限流 / 上限 |
|---|---|---|
| `GET /v1/resolve` | 公开 | 60 次/分钟/IP |
| `GET /v1/suggest` | 公开 | 120 次/分钟/IP |
| `GET /v1/institutions`、`/v1/institutions/{id}` | 公开 | 60 次/分钟/IP |
| `POST /v1/batch` | 请求头 `X-API-Key` | 单次 ≤ 5,000 条 |
| `GET /healthz`、`GET /v1/meta` | 公开 | 无 |

## 示例

### 单条查询

```bash
curl -sG "http://<host>/v1/resolve" \
  --data-urlencode "q=华西医院"
```

```json
{
  "query": "华西医院",
  "status": "matched",
  "institution": {
    "id": "CNH-51-0011",
    "name": "四川大学华西医院（四川省国际医院）",
    "province": "四川省",
    "city": "成都市",
    "status": "active",
    "filing_number": "药临床机构备字2020000142",
    "filing_status": "filed",
    "english_name": "West China Hospital of Sichuan University"
  },
  "matched_alias": {
    "name": "华西医院",
    "kind": "short_name",
    "grade": "A",
    "campus": null
  },
  "candidates": [],
  "data_version": "1.0.0"
}
```

### 省市消歧

```bash
curl -sG "http://<host>/v1/resolve" \
  --data-urlencode "q=协和医院" \
  --data-urlencode "province=湖北"
```

### 批量查询（需要 API Key）

```bash
curl -s -X POST "http://<host>/v1/batch" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: cnh_live_xxxx" \
  -d '{"items":[{"query":"华西医院"},{"query":"PUMCH"},{"query":"未知机构"}]}'
```
