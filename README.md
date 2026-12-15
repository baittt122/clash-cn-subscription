# 国内省份 Clash 订阅（自动生成）

一个会自动更新的 Clash 订阅：从**站大爷(zdaye.com)**免费代理页按省份抓取节点，生成 Clash/Mihomo 可用的配置。节点类型是 `http` / `socks5`，**不含任何翻墙节点**，仅用于国内跨省份出口测试。

## 为什么换成站大爷

之前的 89ip 方案节点质量差（大量"假存活"：端口通但不转发），且归属地 API 会被限流。站大爷的优势：

- 页面**自带省份、协议、运营商、响应时间、检测时间、存活时长**——不用再查归属地 API
- 有 `/free/<省份>/?sleep=1` 筛选页，可按省精准抓，且**只保留响应时间 1 秒内的节点**
- 标注"刚检测/N分钟前"和存活时长，能避开短命节点
- **默认排除北京节点**

## 原理

```
站大爷 /free/<省份>/?sleep=1（响应时间1秒内）──抓取──▶ 带省份/协议/响应时间的节点
                                      │
                      剔除负数/超时值、排除北京、去重
                                      │
                      按省份分组、按响应时间排序（快的在前）
                                      │
                              生成 clash.yaml
                                      │
                     GitHub Actions 每 6 小时自动提交
                                      │
                       订阅 URL = raw.githubusercontent.com/.../clash.yaml
```

节点名带响应时间后缀（如 `广东-广州-15ms-01`），一眼看出快慢。配置带 `url-test` 自动测速组，客户端运行时再筛一遍当前能用的。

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

GitHub Actions 里设了 cron `0 */6 * * *`，每 6 小时（UTC）自动重新抓取、重新生成、自动提交。站大爷有频率限制，不宜太频繁。你只需在 Clash 里开启「订阅自动更新」，节点就会保持最新。

想改频率：编辑 `.github/workflows/update.yml` 里的 cron 表达式。

## 可调参数

在 `generate.py` 顶部或 workflow 的 `env` 里改：

| 参数 | 含义 | 默认 |
|---|---|---|
| `SLEEP` | 响应时间筛选：`1`=1秒内 `2`=3秒内 `3`=5秒内 `4`=10秒内 `5`=15秒内，空=不筛 | 1 |
| `MAX_RESP_MS` | 响应时间二次校验上限（毫秒），超过或负值剔除 | 1000 |
| `EXCLUDE_PROVINCES` | 要排除的省份（中文，逗号分隔） | 北京 |
| `PROVINCES` | 要抓的省份拼音，`all`=全部，或逗号分隔 | all |
| `MAX_PER_PROVINCE` | 每省最多保留节点数 | 40 |
| `MIN_PER_PROVINCE` | 少于几个节点不建省份组 | 1 |
| `TEST_URL` | 自动测速用的地址 | 百度 generate_204 |

省份拼音示例：`shandong`(山东)、`fujian`(福建)、`guangdong`(广东)、`zhejiang`(浙江)、`jiangsu`(江苏)、`sichuan`(四川)… 完整列表见 `generate.py` 的 `PROV_PY`。

想放宽响应时间（比如 3 秒内），把 workflow 里的 `SLEEP` 改成 `2`、`MAX_RESP_MS` 改成 `3000` 即可。想要北京节点就把 `EXCLUDE_PROVINCES` 清空。

本地重新生成：

```bash
python generate.py
# 生成的 clash.yaml 直接导入 Clash 即可
```

## 已知限制

- **站大爷会限流**：短时间密集抓取会触发它的 WAF（405/500），脚本已放慢请求，但某些网络出口仍可能被拦。若抓取失败脚本会保留旧配置。
- **免费节点本质短效**：站大爷标注的存活时长只是它上次检测的结果，节点随时可能失效。配置里的 `🚀 自动测速` 组会在你导入后自动筛出当前能用的。
- **某些省份可能为空**：如福建有时无节点，脚本会自动跳过该省，属正常。

## 重要提醒

1. **仅供合法测试使用**：免费代理来自公开来源，请勿用于任何违法用途。
2. **仓库设 Public**：Private 仓库的 raw 链接需要 token，Clash 无法直接拉取。如果不希望公开，可改用 Gist 或自建图床托管 `clash.yaml`。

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
