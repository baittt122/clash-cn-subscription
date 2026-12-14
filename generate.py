#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动生成 Clash 订阅：拉取免费国内代理 IP -> TCP 实测测活 -> 按省份分类 -> 输出 clash.yaml

改进点（针对"节点全 timeout"）：
  1. 节点池从每源 100 扩到 800，多源聚合
  2. 生成时用原始 TCP connect 预检，当场剔除死节点（LIVE_CHECK=1）
  3. 只对存活节点查归属地，省额度
  4. Clash 配置带 url-test 组，客户端自动测速选最快的活节点

设计用于 GitHub Actions（境外出口）或本地（国内出口）定时运行。
节点类型为 http / socks5，Clash/Mihomo 原生支持，不含任何翻墙节点。
"""

import os
import re
import sys
import json
import time
import socket
import datetime
import concurrent.futures
import urllib.request
import urllib.error

# ---------------- 可配置项 ----------------
NUM_PER_SOURCE = int(os.getenv("NUM_PER_SOURCE", "3000"))  # 每个源拉取数量
GEO_API = os.getenv("GEO_API", "ip-api")                    # ip-api | ipinfo
OUTPUT = os.getenv("OUTPUT", "clash.yaml")
ALIVE_CACHE = os.getenv("ALIVE_CACHE", "alive_cache.json")
MIN_PER_PROVINCE = int(os.getenv("MIN_PER_PROVINCE", "1"))
MAX_PER_PROVINCE = int(os.getenv("MAX_PER_PROVINCE", "60"))
TEST_URL = os.getenv("TEST_URL", "http://www.baidu.com/generate_204")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "300"))

# TCP 预检开关：本地（国内出口）建议开；GitHub Actions（境外出口）建议关，
# 因为很多国内免费代理会拒绝境外 IP，境外测活会误杀。
LIVE_CHECK = os.getenv("LIVE_CHECK", "1") == "1"
PROBE_CONCURRENCY = int(os.getenv("PROBE_CONCURRENCY", "64"))
PROBE_TIMEOUT = float(os.getenv("PROBE_TIMEOUT", "4"))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def http_get(url, timeout=25, headers=None):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


# ---------------- 1. 代理源 ----------------
IP_PORT_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s*[:\：]\s*(\d{2,5})")
IP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def valid_ip_port(ip, port):
    p = int(port)
    parts = ip.split(".")
    return (len(parts) == 4 and all(0 <= int(x) <= 255 for x in parts)
            and 1 <= p <= 65535)


def fetch_89ip(num):
    """89ip.cn - 国内 IP 量大，单次可取 1000+"""
    out = []
    # 分两次拉取，规避单次上限/重复
    for n in (num, max(100, num // 2)):
        try:
            txt = http_get(f"https://www.89ip.cn/tqdl.html?api=1&num={n}", timeout=30)
            for ip, port in IP_PORT_RE.findall(txt):
                if valid_ip_port(ip, port):
                    out.append((ip, int(port), "http"))
        except Exception as e:
            print(f"[warn] 89ip 拉取失败: {e}", file=sys.stderr)
    return out


def fetch_ip3366(num, max_pages=8):
    """ip3366 - 高匿 HTTP，页面 GB2312，多页抓取"""
    out = []
    pages = min(max_pages, max(1, num // 15))
    for page in range(1, pages + 1):
        try:
            req = urllib.request.Request(
                f"http://www.ip3366.net/?stype=1&page={page}",
                headers={"User-Agent": UA},
            )
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
            txt = raw.decode("gb18030", "ignore")
            for ip, port in IP_PORT_RE.findall(txt):
                if valid_ip_port(ip, port):
                    out.append((ip, int(port), "http"))
        except Exception as e:
            print(f"[warn] ip3366 page{page} 失败: {e}", file=sys.stderr)
    return out


def fetch_kuaidaili(num, max_pages=5):
    """快代理免费页 - 高匿 HTTP，作为补充源"""
    out = []
    for page in range(1, max_pages + 1):
        try:
            txt = http_get(
                f"https://www.kuaidaili.com/free/inha/{page}/", timeout=20)
            # 表格列: IP | PORT | 匿名度 | 类型 | 位置 | 响应速度 | 最后验证时间
            for row in re.findall(r"<tr>[\s\S]*?</tr>", txt):
                ipm = IP_PORT_RE.search(row)
                if ipm and valid_ip_port(ipm.group(1), ipm.group(2)):
                    out.append((ipm.group(1), int(ipm.group(2)), "http"))
            time.sleep(0.5)
        except Exception as e:
            print(f"[warn] kuaidaili page{page} 失败: {e}", file=sys.stderr)
    return out


# ---------------- 2. TCP 测活 ----------------
def tcp_alive(item):
    """原始 TCP connect 探活，不走任何 HTTP 代理，最真实"""
    ip, port, _ = item
    try:
        s = socket.create_connection((ip, port), timeout=PROBE_TIMEOUT)
        s.close()
        return True
    except Exception:
        return False


def probe_all(items):
    """并发测活，返回通过的节点"""
    if not LIVE_CHECK:
        print("      LIVE_CHECK=0，跳过 TCP 预检")
        return items
    print(f"      TCP 预检 {len(items)} 个节点 (并发{PROBE_CONCURRENCY}, 超时{PROBE_TIMEOUT}s) ...")
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=PROBE_CONCURRENCY) as ex:
        flags = list(ex.map(tcp_alive, items))
    alive = [it for it, ok in zip(items, flags) if ok]
    print(f"      存活 {len(alive)}/{len(items)} 个，耗时 {time.time()-t0:.1f}s")
    return alive


# ---------------- 3. 归属地查询 ----------------
def geo_ipapi_batch(items):
    """ip-api.com 批量，免费 45 次/分，每次 100 个（境外可用）"""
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
            for row in do(batch):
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
            time.sleep(1.5)
    return result


def geo_ip2location(items):
    """ip2location.io - 免 token，稳定无限流，返回英文省份名（可归一化）"""
    result = {}
    ips = list({ip for ip, _, _ in items})

    def one(ip):
        try:
            d = json.loads(http_get(f"https://api.ip2location.io/?ip={ip}", timeout=12))
            if d.get("country_code"):
                return ip, {
                    "country": d.get("country_code", ""),
                    "province": d.get("region_name", ""),
                    "city": d.get("city_name", ""),
                    "isp": (d.get("asn") or "") if isinstance(d.get("asn"), str) else "",
                }
        except Exception:
            pass
        return ip, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for ip, info in ex.map(one, ips):
            if info:
                result[ip] = info
    return result


def geo_ipwho(items):
    """ipwho.is - 免 token，返回中文可映射的省份"""
    result = {}
    ips = list({ip for ip, _, _ in items})

    def one(ip):
        try:
            d = json.loads(http_get(f"https://ipwho.is/{ip}", timeout=12))
            if d.get("success"):
                return ip, {
                    "country": d.get("country_code", ""),
                    "province": d.get("region", ""),
                    "city": d.get("city", ""),
                    "isp": (d.get("connection") or {}).get("isp", ""),
                }
        except Exception:
            pass
        return ip, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for ip, info in ex.map(one, ips):
            if info:
                result[ip] = info
    return result


def geo_ipinfo(items):
    """ipinfo.io 兜底，无需 token。低并发 + 重试，规避匿名限流。"""
    result = {}
    ips = list({ip for ip, _, _ in items})

    def one(ip):
        for attempt in range(4):
            try:
                d = json.loads(http_get(f"https://ipinfo.io/{ip}/json", timeout=15))
                if d.get("country"):
                    return ip, {
                        "country": d.get("country", ""),
                        "province": d.get("region", ""),
                        "city": d.get("city", ""),
                        "isp": d.get("org", ""),
                    }
            except Exception:
                pass
            time.sleep(1.0 * (attempt + 1))  # 递增退避，缓解限流
        return ip, None

    # 低并发，减少触发 429
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for ip, info in ex.map(one, ips):
            if info:
                result[ip] = info
    return result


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
    "北京市": "北京", "天津市": "天津", "上海市": "上海", "重庆市": "重庆",
}


def normalize_province(name):
    if not name:
        return "未知"
    if name in PROVINCE_CN:
        return PROVINCE_CN[name]
    # ipwho.is 返回 "Zhejiang Sheng" / "Beijing Shi" 这类带后缀的英文名
    cleaned = re.sub(r"\s+(Sheng|Shi|Zangqu|Zizhiqu)$", "", name).strip()
    if cleaned in PROVINCE_CN:
        return PROVINCE_CN[cleaned]
    return cleaned


# ---------------- 4. 生成 Clash 配置 ----------------
def safe_name(s):
    return re.sub(r"[^\w\u4e00-\u9fff\- ]", "", s).strip() or "node"


def build_yaml(grouped, generated_at, total, alive_note=""):
    lines = []
    lines.append("# Clash / Mihomo 国内省份代理订阅")
    lines.append(f"# 自动生成时间: {generated_at}")
    lines.append(f"# 节点总数: {total}  省份数: {len(grouped)}")
    if alive_note:
        lines.append(f"# {alive_note}")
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

    if all_names:
        lines.append("  - name: \"🚀 自动测速\"")
        lines.append("    type: url-test")
        lines.append(f"    url: {TEST_URL}")
        lines.append(f"    interval: {CHECK_INTERVAL}")
        lines.append("    tolerance: 150")
        lines.append("    proxies:")
        for n in all_names:
            lines.append(f"      - \"{n}\"")

    for prov, names in province_groups.items():
        lines.append(f"  - name: \"📍 {prov}\"")
        lines.append("    type: select")
        lines.append("    proxies:")
        for n in names:
            lines.append(f"      - \"{n}\"")

    lines.append("  - name: \"🇨🇳 选省份\"")
    lines.append("    type: select")
    lines.append("    proxies:")
    lines.append("      - \"🚀 自动测速\"")
    for prov in province_groups:
        lines.append(f"      - \"📍 {prov}\"")
    lines.append("      - DIRECT")

    lines.append("")
    lines.append("rules:")
    lines.append(f"  - MATCH,🇨🇳 选省份")
    lines.append("")
    return "\n".join(lines)


# ---------------- 主流程 ----------------
def main():
    # 若指定了缓存且存在，直接复用上次测活结果（避免重复 100s 测活）
    alive = None
    if os.getenv("USE_CACHE") == "1" and os.path.exists(ALIVE_CACHE):
        try:
            cached = json.load(open(ALIVE_CACHE, encoding="utf-8"))
            alive = [tuple(x) for x in cached]
            print(f"[1/5] 复用测活缓存: {len(alive)} 个节点")
        except Exception as e:
            print(f"[warn] 读缓存失败: {e}", file=sys.stderr)

    if alive is None:
        print("[1/5] 拉取免费代理源 ...")
        items = []
        for fn in (fetch_89ip, fetch_ip3366, fetch_kuaidaili):
            got = fn(NUM_PER_SOURCE)
            print(f"      {fn.__name__}: {len(got)} 个")
            items.extend(got)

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

        print("[2/5] TCP 测活，剔除死节点 ...")
        alive = probe_all(uniq)
        if LIVE_CHECK and not alive:
            print("[error] 预检后无存活节点，保留旧配置", file=sys.stderr)
            return 0
        # 存缓存供后续调参复用
        try:
            json.dump(alive, open(ALIVE_CACHE, "w", encoding="utf-8"))
            print(f"      已缓存 {len(alive)} 个存活节点 -> {ALIVE_CACHE}")
        except Exception as e:
            print(f"[warn] 写缓存失败: {e}", file=sys.stderr)

    print("[3/5] 查询存活节点归属地 ...")
    GEO_CACHE = os.getenv("GEO_CACHE", "geo_cache.json")
    geo = None
    if os.getenv("USE_GEO_CACHE") == "1" and os.path.exists(GEO_CACHE):
        try:
            geo = json.load(open(GEO_CACHE, encoding="utf-8"))
            print(f"      复用归属地缓存: {len(geo)} 个")
        except Exception:
            geo = None
    if not geo:
        if GEO_API == "ip2location":
            geo = geo_ip2location(alive)
        elif GEO_API == "ipwho":
            geo = geo_ipwho(alive)
        elif GEO_API == "ipinfo":
            geo = geo_ipinfo(alive)
        else:
            geo = geo_ipapi_batch(alive)
            if not geo:
                print("      ip-api 无结果，回退 ip2location.io")
                geo = geo_ip2location(alive)
        print(f"      拿到归属地: {len(geo)} 个")
        try:
            json.dump(geo, open(GEO_CACHE, "w", encoding="utf-8"))
        except Exception:
            pass

    print("[4/5] 按省份分组 ...")
    grouped = {}
    for ip, port, ptype in alive:
        info = geo.get(ip)
        if not info:
            continue
        country = info.get("country", "")
        prov = normalize_province(info.get("province", ""))
        cn_codes = ("CN", "China", "中国", "HK", "Hong Kong",
                    "MO", "Macau", "TW", "Taiwan")
        if country not in cn_codes:
            continue
        if prov in ("未知", ""):
            continue
        grouped.setdefault(prov, []).append(
            (ip, port, ptype, info.get("city", ""), info.get("isp", "")))

    total = 0
    for prov in grouped:
        grouped[prov] = grouped[prov][:MAX_PER_PROVINCE]
        total += len(grouped[prov])
    print(f"      省份: {list(grouped.keys())}")
    print(f"      有效节点: {total} 个")

    if total == 0:
        print("[error] 过滤后无国内节点，保留旧配置", file=sys.stderr)
        return 0

    print("[5/5] 生成 Clash 配置 ...")
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    stamp = now.strftime("%Y-%m-%d %H:%M:%S UTC+8")
    note = f"TCP 预检存活 {len(alive)} 个节点" if LIVE_CHECK else "未做 TCP 预检(境外生成)"
    yaml_text = build_yaml(grouped, stamp, total, note)
    with open(OUTPUT, "w", encoding="utf-8") as f:
        f.write(yaml_text)
    print(f"      已写入 {OUTPUT} ({len(yaml_text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
