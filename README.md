# 国内省份 Clash 订阅（自动生成）

一个会自动更新的 Clash 订阅：从免费代理源拉取中国大陆代理 IP，按省份分类，生成 Clash/Mihomo 可用的配置。节点类型是 `http` / `socks5`，**不含任何翻墙节点**，仅用于国内跨省份出口测试。

## 原理

```
89ip / ip3366 / 快代理 ──拉取──▶  数千个 IP:端口（大池子）
                                      │
                    TCP 预检测活：当场剔除死节点（本地运行时）
                                      │
                          ip-api / ipinfo 查归属地（省份/城市）
                                      │
                              按省份分组、生成 clash.yaml
                                      │
                     GitHub Actions 每 3 小时自动提交
                                      │
                       订阅 URL = raw.githubusercontent.com/.../clash.yaml
```

**关键改进**：之前节点"全 timeout"，根因是免费池子小、且生成时未测活（等导入时节点已死）。现在：
- 池子从每源 100 扩到 3000；
- 生成时用原始 TCP 连接预检，把连不上的当场剔除（实测 3000 个里约 400 个能连）；
- Clash 配置带 `url-test` 自动测速组，客户端运行时再筛一遍当前能用的。

## 部署步骤（约 5 分钟）

### 1. 创建 GitHub 仓库
- 打开 https://github.com/new
- 仓库名随便，例如 `cn-proxy-sub`（**建议设为 Public**，这样 raw 链接才能直接访问）
- 不要勾选任何初始化选项，直接 Create repository

### 2. 上传本目录的文件
把这个文件夹里的**全部文件**（包括隐藏的 `.github` 目录）上传到仓库：

```bash
cd clash-cn-subscription
git init
git remote add origin https://github.com/你的用户名/cn-proxy-sub.git
git add -A
git commit -m "init"
git branch -M main
git push -u origin main
```

> Windows 用户如果不熟悉命令行：直接在网页上点 "uploading an existing file"，把 `generate.py`、`README.md` 拖进去；`.github/workflows/update.yml` 需要单独新建文件夹上传（网页支持拖拽文件夹）。

### 3. 开启 Actions 写权限
- 仓库页面 → **Settings** → 左侧 **Actions** → **General**
- 找到 **Workflow permissions**，勾选 **Read and write permissions**
- 保存

### 4. 手动跑一次
- 仓库页面 → **Actions** 标签 → 左侧选 "更新国内省份 Clash 订阅" → **Run workflow**
- 等几十秒，跑完后仓库根目录会出现 `clash.yaml`

### 5. 拿到订阅 URL
订阅地址就是 `clash.yaml` 的 raw 链接：

```
https://raw.githubusercontent.com/你的用户名/cn-proxy-sub/main/clash.yaml
```

把它填进 Clash Verge / ClashX Meta / FlClash / OpenClash 的「订阅链接」即可。客户端里会看到：

- **🇨🇳 选省份** —— 顶层策略组，里面按省份列节点，选哪个省就走哪个省出口
- **📍 山东 / 📍 福建 / ...** —— 每个省一个组，组内是该省的具体节点
- **🚀 自动测速** —— 用百度测延迟，自动选最快的国内节点

## 自动更新

GitHub Actions 里设了 cron `0 */3 * * *`，每 3 小时（UTC）自动重新拉取、重新生成、自动提交。你只需在 Clash 里开启「订阅自动更新」，节点就会保持最新。

想改频率：编辑 `.github/workflows/update.yml` 里的 cron 表达式。

## 可调参数

在 `generate.py` 顶部或 workflow 的 `env` 里改：

| 参数 | 含义 | 默认 |
|---|---|---|
| `NUM_PER_SOURCE` | 每个源拉取数量 | 3000 |
| `MAX_PER_PROVINCE` | 每省最多保留节点数 | 60 |
| `MIN_PER_PROVINCE` | 少于几个节点不建省份组 | 1 |
| `GEO_API` | 归属地接口 `ip2location` / `ip-api` / `ipwho` / `ipinfo` | ip2location |
| `LIVE_CHECK` | 是否 TCP 预检测活（`1` 开 / `0` 关） | 1 |
| `PROBE_CONCURRENCY` | 测活并发数 | 64 |
| `PROBE_TIMEOUT` | 测活超时秒数 | 4 |
| `TEST_URL` | 自动测速用的地址 | 百度 generate_204 |

**关于 `LIVE_CHECK`**：
- GitHub Actions 是**境外出口**，很多国内代理拒绝境外 IP，预检会误杀，所以 workflow 里设为 `0`。
- 你在**国内网络**上本地跑脚本时，设为 `1` 才能真实测活、剔除死节点。

本地生成一份"实测能连"的配置（推荐，节点质量更高）：

```bash
GEO_API=ipinfo LIVE_CHECK=1 python generate.py
# 生成的 clash.yaml 直接导入 Clash 即可
```

参数说明：`USE_CACHE=1` 可复用上次测活结果（存活节点缓存在 `alive_cache.json`），避免每次都花约 1-2 分钟重新测活；节点失效后去掉该参数重跑即可刷新。

## 重要提醒

1. **免费代理质量有限**：存活时间通常 10-30 分钟，有效率 20%-30%，且多数是机房 IP。订阅里的节点随时可能失效，Clash 测速会帮你筛出当前能用的。这不是稳定生产力方案，适合测试、临时验证场景。
2. **大陆省份判定依赖归属数据库**：极少数 IP 会被标成"未知"而被过滤掉，属正常现象。
3. **仅供合法测试使用**：免费代理来自公开来源，请勿用于任何违法用途。
4. **仓库设 Public**：Private 仓库的 raw 链接需要 token，Clash 无法直接拉取。如果不希望公开，可改用 Gist 或自建图床托管 `clash.yaml`。

## 附：国内各省网站可达性检测（cn_probe.py）

这是一个**独立工具**，和上面的订阅生成无关。用途：检测某个网址在**中国大陆各省**的访问结果（状态码、跳转、失败原因），基于宝塔拨测的开放接口，无需验证码、无需登录。

典型场景：想知道"某网站在国内哪些省能打开、是不是跳转到别处"。

### 用法

```bash
# 安装依赖（只需一次）
pip install websocket-client

# 检测默认目标，统计各省结果
python cn_probe.py

# 指定网址
python cn_probe.py "https://example.com/"

# 跟随 302 跳转，看最终落地页
python cn_probe.py "https://example.com/" --follow
```

### 输出

终端打印各省节点汇总（状态分布、HTTP 状态码、失败原因、跳转目标），并保存 `cn_probe_result.json`。

### 说明

- 节点来自宝塔拨测的国内探针，覆盖全国各省电信/联通/移动线路。
- 这是**检测工具**，返回的是访问结果，**不是代理节点**，不能导入 Clash 当节点用。
- 仅供合法测试使用。
