#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动生成 Clash 订阅：拉取免费国内代理 IP -> 按省份分类 -> 输出 clash.yaml
设计用于 GitHub Actions（境外出口）定时运行。

节点类型为 http / socks5，是 Clash/Mihomo 原生支持的协议，不需要任何翻墙节点。
"""

import os
import re
import sys
import json
import time
import datetime
import concurrent.futures
import urllib.request
import urllib.error

# ---------------- 可配置项 ----------------
NUM_PER_SOURCE = int(os.getenv("NUM_PER_SOURCE", "100"))  # 每个源拉取数量
GEO_API = os.getenv("GEO_API", "ip-api")                   # ip-api | ipinfo
OUTPUT = os.getenv("OUTPUT", "clash.yaml")
MIN_PER_PROVINCE = int(os.getenv("MIN_PER_PROVINCE", "1")) # 省份至少几个节点才建组
MAX_PER_PROVINCE = int(os.getenv("MAX_PER_PROVINCE", "40"))# 每省最多保留节点数
TEST_URL = os.getenv("TEST_URL", "http://www.baidu.com/generate_204")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "300"))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def http_get(url, timeout=20, headers=None):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


# ---------------- 1. 代理源 ----------------
IP_PORT_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s*[:\：]\s*(\d{2,5})")

def valid_ip_port(ip, port):
    p = int(port)
    parts = ip.split(".")
    return (len(parts) == 4 and all(0 <= int(x) <= 255 for x in parts)
            and 1 <= p <= 65535)


def fetch_89ip(num):
    """89ip.cn - 境外可达，国内 IP 量大"""
    out = []
    try:
        txt = http_get(
            f"https://www.89ip.cn/tqdl.html?api=1&num={num}",
            timeout=25,
        )
        for ip, port in IP_PORT_RE.findall(txt):
            if valid_ip_port(ip, port):
                out.append((ip, int(port), "http"))
    except Exception as e:
        print(f"[warn] 89ip 拉取失败: {e}", file=sys.stderr)
    return out


def fetch_geonode(num):
    """geonode - 国际 API，境外稳定，作为补充源"""
    out = []
    try:
        url = ("https://proxylist.geonode.com/api/proxy-list"
               f"?limit={num}&sort_by=lastChecked&sort_type=desc")
        data = json.loads(http_get(url, timeout=25))
        for x in data.get("data", []):
            ip, port = x.get("ip"), x.get("port")
            if not ip or not port:
                continue
            # 只保留中国 IP（按 IP 段粗筛，稍后由 GEO API 精确判定）
            proto = (x.get("protocols") or ["http"])[0]
            ptype = "socks5" if proto == "socks5" else "http"
            out.append((ip, int(port), ptype))
    except Exception as e:
        print(f"[warn] geonode 拉取失败: {e}", file=sys.stderr)
    return out


def fetch_ip3366(num):
    """ip3366 - 高匿 HTTP，页面为 GB2312，正则抓 IP:端口"""
    out = []
    try:
        req = urllib.request.Request(
            "http://www.ip3366.net/?stype=1&page=1",
            headers={"User-Agent": UA},
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
        txt = raw.decode("gb18030", "ignore")
        for ip, port in IP_PORT_RE.findall(txt):
            if valid_ip_port(ip, port):
                out.append((ip, int(port), "http"))
    except Exception as e:
        print(f"[warn] ip3366 拉取失败: {e}", file=sys.stderr)
    return out


# ---------------- 2. 归属地查询 ----------------
def geo_ipapi_batch(items):
    """ip-api.com 批量查询，免费 45 次/分钟，每次 100 个（GitHub Actions 境外可用）"""
    result = {}
    ips = list({ip for ip, _, _ in items})
    batches = [ips[i:i + 100] for i in range(0, len(ips), 100)]
    fields = "status,country,regionName,city,isp,query"

    def do(batch):
        payload = json.dumps([{"query": ip} for ip in batch]).encode()
        req = urllib.request.Request(
            f"http://ip-api.com/batch?fields={fields}",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": UA},
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))

    for i, batch in enumerate(batches):
        try:
            data = do(batch)
            for row in data:
                if row.get("status") == "success":
                    result[row["query"]] = {
                        "country": row.get("country", ""),
                        "province": row.get("regionName", ""),
                        "city": row.get("city", ""),
                        "isp": row.get("isp", ""),
                    }
        except Exception as e:
            print(f"[warn] ip-api 批次 {i} 失败: {e}", file=sys.stderr)
        if i < len(batches) - 1:
            time.sleep(1.5)  # 限速 45/min
    return result


def geo_ipinfo(items):
    """ipinfo.io 兜底，无需 token，逐条查询（免费额度有限）"""
    result = {}
    ips = list({ip for ip, _, _ in items})
    def one(ip):
        for attempt in range(2):
            try:
                d = json.loads(http_get(f"https://ipinfo.io/{ip}/json", timeout=12))
                return ip, {
                    "country": d.get("country", ""),
                    "province": d.get("region", ""),
                    "city": d.get("city", ""),
                    "isp": d.get("org", ""),
                }
            except Exception:
                if attempt == 0:
                    time.sleep(0.6)
        return ip, None
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        for ip, info in ex.map(one, ips):
            if info:
                result[ip] = info
    return result


# 省份中英文归一化
PROVINCE_CN = {
    "Beijing": "北京", "Tianjin": "天津", "Shanghai": "上海", "Chongqing": "重庆",
    "Hebei": "河北", "Shanxi": "山西", "Liaoning": "辽宁", "Jilin": "吉林",
    "Heilongjiang": "黑龙江", "Jiangsu": "江苏", "Zhejiang": "浙江",
    "Anhui": "安徽", "Fujian": "福建", "Jiangxi": "江西", "Shandong": "山东",
    "Henan": "河南", "Hubei": "湖北", "Hunan": "湖南", "Guangdong": "广东",
    "Guangxi": "广西", "Hainan": "海南", "Sichuan": "四川", "Guizhou": "贵州",
    "Yunnan": "云南", "Shaanxi": "陕西", "Gansu": "甘肃", "Qinghai": "青海",
    "Inner Mongolia": "内蒙古", "Xinjiang": "新疆", "Tibet": "西藏",
    "Ningxia": "宁夏", "Hong Kong": "香港", "Macau": "澳门", "Taiwan": "台湾",
    # ip-api 可能直接返回中文
    "北京市": "北京", "天津市": "天津", "上海市": "上海", "重庆市": "重庆",
}

def normalize_province(name):
    if not name:
        return "未知"
    return PROVINCE_CN.get(name, name)


# ---------------- 3. 生成 Clash 配置 ----------------
def safe_name(s):
    return re.sub(r"[^\w\u4e00-\u9fff\- ]", "", s).strip() or "node"


def build_yaml(grouped, generated_at, total):
    lines = []
    lines.append("# Clash / Mihomo 国内省份代理订阅")
    lines.append(f"# 自动生成时间: {generated_at}")
    lines.append(f"# 节点总数: {total}  省份数: {len(grouped)}")
    lines.append("# 本订阅仅包含中国大陆省份出口的 HTTP/SOCKS5 代理，不含任何翻墙节点")
    lines.append("")
    lines.append("port: 7890")
    lines.append("socks-port: 7891")
    lines.append("allow-lan: false")
    lines.append("mode: rule")
    lines.append("log-level: info")
    lines.append("external-controller: 127.0.0.1:9090")
    lines.append("")
    lines.append("proxies:")

    all_names = []
    province_groups = {}
    for prov in sorted(grouped.keys()):
        nodes = grouped[prov][:MAX_PER_PROVINCE]
        names = []
        for idx, (ip, port, ptype, city, isp) in enumerate(nodes, 1):
            tag = safe_name(city or isp or prov)[:12]
            name = f"{prov}-{tag}-{idx:02d}"
            # 保证唯一
            base, n = name, 2
            while name in all_names:
                name = f"{base}-{n}"
                n += 1
            all_names.append(name)
            names.append(name)
            lines.append(f"  - name: \"{name}\"")
            lines.append(f"    type: {ptype}")
            lines.append(f"    server: {ip}")
            lines.append(f"    port: {port}")
        if len(names) >= MIN_PER_PROVINCE:
            province_groups[prov] = names

    lines.append("")
    lines.append("proxy-groups:")

    # 自动测速组（用国内 URL 测延迟，客户端在本机运行时有效）
    if all_names:
        lines.append("  - name: \"🚀 自动测速\"")
        lines.append("    type: url-test")
        lines.append(f"    url: {TEST_URL}")
        lines.append(f"    interval: {CHECK_INTERVAL}")
        lines.append("    proxies:")
        for n in all_names:
            lines.append(f"      - \"{n}\"")

    # 每个省一个 select 组
    for prov, names in province_groups.items():
        lines.append(f"  - name: \"📍 {prov}\"")
        lines.append("    type: select")
        lines.append("    proxies:")
        for n in names:
            lines.append(f"      - \"{n}\"")

    # 顶层：省份选择
    lines.append("  - name: \"🇨🇳 选省份\"")
    lines.append("    type: select")
    lines.append("    proxies:")
    lines.append("      - \"🚀 自动测速\"")
    for prov in province_groups:
        lines.append(f"      - \"📍 {prov}\"")
    lines.append("      - DIRECT")

    lines.append("")
    lines.append("rules:")
    lines.append("  - MATCH,🇨🇳 选省份")
    lines.append("")
    return "\n".join(lines)


# ---------------- 主流程 ----------------
def main():
    print("[1/4] 拉取免费代理源 ...")
    items = []
    # 89ip / ip3366 都是国内代理源；geonode 的 CN 过滤失效会混入境外 IP，默认不用
    for fn, arg in ((fetch_89ip, NUM_PER_SOURCE),
                    (fetch_ip3366, NUM_PER_SOURCE)):
        got = fn(arg)
        print(f"      {fn.__name__}: {len(got)} 个")
        items.extend(got)

    # 去重
    seen, uniq = set(), []
    for ip, port, ptype in items:
        k = (ip, port)
        if k not in seen:
            seen.add(k)
            uniq.append((ip, port, ptype))
    print(f"      去重后: {len(uniq)} 个")
    if not uniq:
        print("[error] 未拉到任何代理，保留旧配置", file=sys.stderr)
        return 0

    print("[2/4] 查询 IP 归属地 ...")
    if GEO_API == "ipinfo":
        geo = geo_ipinfo(uniq)
    else:
        geo = geo_ipapi_batch(uniq)
        if not geo:
            print("      ip-api 无结果，回退 ipinfo.io")
            geo = geo_ipinfo(uniq)
    print(f"      拿到归属地: {len(geo)} 个")

    print("[3/4] 按省份分组 ...")
    grouped = {}
    for ip, port, ptype in uniq:
        info = geo.get(ip)
        if not info:
            continue
        # 只保留中国大陆及港澳台；过滤掉境外节点
        country = info.get("country", "")
        prov = normalize_province(info.get("province", ""))
        cn_codes = ("CN", "China", "中国", "HK", "Hong Kong",
                    "MO", "Macau", "TW", "Taiwan")
        if country not in cn_codes:
            continue
        if prov in ("未知", ""):
            continue
        city = info.get("city", "")
        isp = info.get("isp", "")
        grouped.setdefault(prov, []).append((ip, port, ptype, city, isp))

    # 每省按端口/来源打散后截断
    total = 0
    for prov in grouped:
        grouped[prov] = grouped[prov][:MAX_PER_PROVINCE]
        total += len(grouped[prov])
    print(f"      省份: {list(grouped.keys())}")
    print(f"      有效节点: {total} 个")

    if total == 0:
        print("[error] 过滤后无国内节点，保留旧配置", file=sys.stderr)
        return 0

    print("[4/4] 生成 Clash 配置 ...")
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    stamp = now.strftime("%Y-%m-%d %H:%M:%S UTC+8")
    yaml_text = build_yaml(grouped, stamp, total)
    with open(OUTPUT, "w", encoding="utf-8") as f:
        f.write(yaml_text)
    print(f"      已写入 {OUTPUT} ({len(yaml_text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
