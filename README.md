# 国内省份 Clash 订阅

自用。从站大爷按省抓国内代理节点，GitHub Actions 每小时自动生成 `clash.yaml`。

## 订阅链接

```
https://raw.githubusercontent.com/你的用户名/cn-proxy-sub/main/clash.yaml
```

国内直连不稳就用镜像（仓库保持 Public）：

```
https://cdn.jsdelivr.net/gh/你的用户名/cn-proxy-sub@main/clash.yaml
https://raw.gitmirror.com/你的用户名/cn-proxy-sub/main/clash.yaml
```

## 维护

- 更新频率：`.github/workflows/update.yml` 的 cron，默认 `0 * * * *`（每小时）。站大爷限流时脚本会保留上一份配置。
- 参数：改 `generate.py` 顶部或 workflow 的 `env`（`PROVINCES`、`SLEEP`、`MAX_RESP_MS`、`EXCLUDE_PROVINCES`、`MAX_PER_PROVINCE` 等，详见 `generate.py`）。
- 本地重新生成：`python generate.py`

## cn_probe.py

独立的国内各省网站可达性检测工具（宝塔拨测接口）：

```bash
pip install websocket-client        # 首次
python cn_probe.py "https://example.com/" [--follow]
```

输出各省状态汇总并保存 `cn_probe_result.json`。
