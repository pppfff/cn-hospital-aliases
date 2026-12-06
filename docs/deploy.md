# 腾讯云 Lighthouse（香港）部署指南

## 1. 服务器前置检查

登录 Lighthouse 后检查 Docker 与 80/443 端口占用情况：

```bash
docker --version
docker compose version
sudo ss -tlnp | grep -E ':80 |:443 ' || echo "80/443 空闲"
```

## 2. 准备部署目录与环境变量

```bash
sudo mkdir -p /opt/cn-hospital-aliases
sudo chown -R $USER:$USER /opt/cn-hospital-aliases
cd /opt/cn-hospital-aliases
```

从仓库复制 `service/compose.yaml`、`service/Caddyfile` 和 `service/.env.example`（重命名为 `.env`），按需填写：

- `CNH_API_KEY_HASHES`：通过 `python tools/gen_api_key.py` 生成的 SHA-256 哈希（多个用英文逗号分隔）。
- `CNH_FEEDBACK_GITHUB_TOKEN`：仅授予本仓库 `Issues: Read and write` 权限的 Fine-grained GitHub PAT。

## 3. 启动服务（两种模式）

### 情况 A：80/443 端口空闲（推荐，使用 Caddy）

```bash
docker compose up -d
curl -s http://127.0.0.1:8000/healthz
```

> 暂无域名阶段，`Caddyfile` 默认监听 `:80`（HTTP）。后续绑定域名时，只需修改 `Caddyfile` 将 `:80` 替换为您的域名并执行 `docker compose reload caddy`，Caddy 会自动申请并续期 HTTPS 证书。

### 情况 B：服务器已有 Nginx / 宝塔面板占用 80/443

只启动 `app` 容器（默认仅监听 `127.0.0.1:8000`）：

```bash
docker compose up -d app
```

在现有 Nginx 中新增站点反代：

```nginx
server {
    listen 80;
    server_name _; # 有域名后替换为域名并配置 SSL
    client_max_body_size 3m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## 4. 配置 GitHub Actions 自动部署与 PyPI 发版

在 GitHub 仓库 `Settings -> Secrets and variables -> Actions` 中配置：

- **Secrets**（用于 `deploy.yml`）：
  - `LIGHTHOUSE_HOST`：服务器公网 IP
  - `LIGHTHOUSE_USER`：SSH 用户名
  - `LIGHTHOUSE_SSH_KEY`：部署专用私钥
  - `LIGHTHOUSE_PORT`：可选，默认 `22`
- **Variables**（用于 `release.yml`）：
  - `ENABLE_PYPI_PUBLISH`：在 PyPI 完成 Trusted Publishing 绑定后设为 `true`

## 5. 配置月度 CFDI 自动同步（systemd timer）

```bash
git clone https://github.com/pppfff/cn-hospital-aliases.git /opt/cn-hospital-aliases/repo
cd /opt/cn-hospital-aliases/repo
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

创建 `/opt/cn-hospital-aliases/sync.env`（`chmod 600`），写入仅具备本仓库 `Contents: write` 与 `Pull requests: write` 权限的 `GITHUB_TOKEN=...`，然后启用定时器：

```bash
sudo cp service/sync/cfdi-sync.service /etc/systemd/system/
sudo cp service/sync/cfdi-sync.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cfdi-sync.timer
systemctl list-timers cfdi-sync.timer
```

> **提示**：如香港 IP 抓取 CFDI 列表遇到拦截，脚本会立即安全停止而不尝试绕过；届时可在国内网络本机运行 `python tools/sync_cfdi.py && python tools/cfdi_diff.py` 后手动提交 PR。
