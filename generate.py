#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动生成 Clash 订阅：从站大爷(zdaye.com)免费代理页抓取 -> 生成 Clash 配置。

筛选条件（对应站大爷免费页的筛选控件）：
  - sleep=1    响应时间 1 秒内（页面参数 sleep：1=1秒 2=3秒 3=5秒 4=10秒 5=15秒）
  - 只保留 HTTP / SOCKS5（Clash 原生支持）
  - 排除指定省份（默认排除北京）
  - 二次校验：响应时间 > MAX_RESP_MS 或为负数的异常值直接剔除

站大爷页面自带：IP、端口、协议、省份、运营商、检测新鲜度、存活时长、响应时间，
不需要再查归属地 API（彻底绕开 ipinfo/ip-api 限流）。

节点类型是 http / socks5，不含任何翻墙节点，仅用于国内跨省份出口测试。
"""

import os
import re
import sys
import time
import datetime
import subprocess

# ---------------- 可配置项 ----------------
OUTPUT = os.getenv("OUTPUT", "clash.yaml")
MAX_PER_PROVINCE = int(os.getenv("MAX_PER_PROVINCE", "40"))
MIN_PER_PROVINCE = int(os.getenv("MIN_PER_PROVINCE", "1"))
TEST_URL = os.getenv("TEST_URL", "http://www.baidu.com/generate_204")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "300"))

# 响应时间筛选：站大爷 sleep 参数。1=1秒内 2=3秒内 3=5秒内 4=10秒内 5=15秒内，空=不筛选
SLEEP = os.getenv("SLEEP", "1")
# 二次校验上限（毫秒）：响应时间超过此值剔除；负数异常值也剔除
MAX_RESP_MS = int(os.getenv("MAX_RESP_MS", "1000"))
# 要排除的省份（中文，逗号分隔）。默认排除北京
EXCLUDE_PROVINCES = os.getenv("EXCLUDE_PROVINCES", "北京")
# 要抓取的省份页（拼音），all 表示抓全部（排除省份除外）
PROVINCES = os.getenv("PROVINCES", "all")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# 站大爷省份拼音 -> 中文
PROV_PY = {
    "beijing": "北京", "tianjin": "天津", "shanghai": "上海", "chongqing": "重庆",
    "hebei": "河北", "shanxi": "山西", "liaoning": "辽宁", "jilin": "吉林",
    "jiangsu": "江苏", "zhejiang": "浙江", "anhui": "安徽", "fujian": "福建",
    "jiangxi": "江西", "shandong": "山东", "henan": "河南", "hubei": "湖北",
    "hunan": "湖南", "guangdong": "广东", "gansu": "甘肃", "sichuan": "四川",
    "guizhou": "贵州", "hainan": "海南", "heilongjiang": "黑龙江",
    "yunnan": "云南", "qinghai": "青海", "shanxi2": "陕西", "guangxi": "广西",
    "xizang": "西藏", "ningxia": "宁夏", "neimenggu": "内蒙古", "xinjiang": "新疆",
}

EXCLUDE_SET = {p.strip() for p in EXCLUDE_PROVINCES.split(",") if p.strip()}


def page_url(path=""):
    """构造带筛选参数的 URL"""
    url = "https://www.zdaye.com/free/" + path
    if SLEEP:
        url += "?sleep=" + SLEEP
    return url


def http_get(url, timeout=20):
    """用 curl 抓取：站大爷对 Python urllib 的出口限流更严，curl 更稳"""
    cmd = ["curl", "-k", "--ssl-no-revoke", "-sS", "-L",
           "--max-time", str(timeout),
           "-H", f"User-Agent: {UA}",
           "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "-H", "Accept-Language: zh-CN,zh;q=0.9",
           "-H", "Referer: https://www.zdaye.com/", url]
    r = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
    if r.returncode != 0:
        raise RuntimeError(f"curl 失败: {r.stderr.decode('utf-8', 'ignore')[:100]}")
    text = r.stdout.decode("utf-8", "ignore")
    if "proxy_ip" not in text and ("405" in text[:200] or "500" in text[:200]):
        raise RuntimeError("被 WAF/限流拦截")
    return text


def parse_page(html, default_prov=""):
    """解析站大爷免费页 -> [(ip, port, ptype, prov, location, fresh, alive, resp_ms)]"""
    out = []
    rows = re.findall(r'<ul class="ul-row">([\s\S]*?)</ul>', html, re.S)
    for row in rows:
        m_ip = re.search(r'proxy_ip">([\d.]+)<', row)
        m_port = re.search(r'proxy_port">Port：(\d+)', row)
        if not (m_ip and m_port):
            continue
        ip, port = m_ip.group(1), m_port.group(1)

        m_proto = re.search(r'protocol_span_(\w+)">([\w]+)<', row)
        proto_raw = m_proto.group(2).upper() if m_proto else "HTTP"
        ptype = "socks5" if "SOCKS5" in proto_raw else ("http" if "HTTP" in proto_raw else "")
        if not ptype:  # HTTPS/SOCKS4 等 Clash 支持不佳，跳过
            continue

        # 响应时间：进度条旁 <span style="color:#42464b">&nbsp;2715</span>
        m_resp = re.search(r'color:#42464b">&nbsp;(-?\d+)<', row)
        resp_ms = int(m_resp.group(1)) if m_resp else -1
        if resp_ms < 0 or resp_ms > MAX_RESP_MS:  # 剔除异常负值与超时节点
            continue

        m_loc = re.search(r'<li class="ul-cell"[^>]*title="([^"]*)"', row)
        if not m_loc:
            m_loc = re.search(r'<li class="ul-cell"[^>]*>([^<]*(?:省|市|中国)[^<]*)</li>', row)
        location = m_loc.group(1).strip() if m_loc else ""
        prov = ""
        for cn in PROV_PY.values():
            if location.startswith(cn) or cn in location[:6]:
                prov = cn
                break
        if not prov:
            prov = default_prov
        if prov in EXCLUDE_SET:  # 排除指定省份（如北京）
            continue

        m_fresh = re.search(r'time_desc"><i[^>]*></i>&nbsp;([^<]+)<', row)
        fresh = m_fresh.group(1).strip() if m_fresh else ""
        m_alive = re.search(r'ul-cell mtd">([^<]+)<', row)
        alive = m_alive.group(1).strip() if m_alive else ""
        out.append((ip, int(port), ptype, prov, location, fresh, alive, resp_ms))
    return out


def fetch_all():
    """抓取站大爷：免费主页 + 各省份页（均带响应时间筛选）"""
    items = []
    provs = list(PROV_PY.keys()) if PROVINCES == "all" else [
        p.strip() for p in PROVINCES.split(",") if p.strip() in PROV_PY]

    try:
        html = http_get(page_url(), timeout=25)
        got = parse_page(html)
        print(f"      free 主页: {len(got)} 个")
        items.extend(got)
    except Exception as e:
        print(f"[warn] free 主页失败: {e}", file=sys.stderr)

    for py in provs:
        cn = PROV_PY[py]
        if cn in EXCLUDE_SET:
            continue
        try:
            html = http_get(page_url(py + "/"), timeout=20)
            got = parse_page(html, default_prov=cn)
            print(f"      {cn}({py}): {len(got)} 个")
            items.extend(got)
            time.sleep(0.3)
        except Exception as e:
            print(f"[warn] {cn} 页失败: {e}", file=sys.stderr)
    return items


def safe_name(s):
    return re.sub(r"[^\w\u4e00-\u9fff\- ]", "", s).strip() or "node"


def build_yaml(grouped, generated_at, total):
    lines = [
        "# Clash / Mihomo 国内省份代理订阅（来源：站大爷免费代理）",
        f"# 生成时间: {generated_at}",
        f"# 节点总数: {total}  省份数: {len(grouped)}",
        f"# 筛选: 响应时间 ≤ {MAX_RESP_MS}ms(站大爷 sleep={SLEEP}) | 排除省份: {EXCLUDE_PROVINCES or '无'}",
        "# 节点名后缀为响应时间(ms)，越小越快；仅含 HTTP/SOCKS5 国内代理",
        "", "port: 7890", "socks-port: 7891", "allow-lan: false",
        "mode: rule", "log-level: info", "external-controller: 127.0.0.1:9090",
        "", "proxies:",
    ]
    all_names, province_groups = [], {}
    for prov in sorted(grouped.keys()):
        nodes = grouped[prov][:MAX_PER_PROVINCE]
        names = []
        for idx, (ip, port, ptype, city, resp) in enumerate(nodes, 1):
            tag = safe_name(city or prov)[:10]
            name = f"{prov}-{tag}-{resp}ms-{idx:02d}"
            base, n = name, 2
            while name in all_names:
                name = f"{base}-{n}"
                n += 1
            all_names.append(name)
            names.append(name)
            lines += [f"  - name: \"{name}\"", f"    type: {ptype}",
                      f"    server: {ip}", f"    port: {port}"]
        if len(names) >= MIN_PER_PROVINCE:
            province_groups[prov] = names

    lines += ["", "proxy-groups:"]
    if all_names:
        lines += ["  - name: \"🚀 自动测速\"", "    type: url-test",
                  f"    url: {TEST_URL}", f"    interval: {CHECK_INTERVAL}",
                  "    tolerance: 150", "    proxies:"]
        lines += [f"      - \"{n}\"" for n in all_names]
    for prov, names in province_groups.items():
        lines += [f"  - name: \"📍 {prov}\"", "    type: select", "    proxies:"]
        lines += [f"      - \"{n}\"" for n in names]
    lines += ["  - name: \"🇨🇳 选省份\"", "    type: select", "    proxies:",
              "      - \"🚀 自动测速\""]
    lines += [f"      - \"📍 {p}\"" for p in province_groups]
    lines += ["      - DIRECT", "", "rules:", "  - MATCH,🇨🇳 选省份", ""]
    return "\n".join(lines)


def main():
    print(f"[1/3] 从站大爷抓取（响应时间 ≤ {MAX_RESP_MS}ms, 排除 {EXCLUDE_PROVINCES or '无'}）...")
    items = fetch_all()
    print(f"      共抓取 {len(items)} 个")

    seen, uniq = set(), []
    for it in items:
        k = (it[0], it[1])
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    print(f"      去重后 {len(uniq)} 个")

    print("[2/3] 按省份分组、按响应时间排序（快的在前）...")
    grouped = {}
    for ip, port, ptype, prov, location, fresh, alive, resp in uniq:
        if not prov or prov in EXCLUDE_SET:
            continue
        city = location.split()[0].replace("省", "").replace("市", "") if location else prov
        grouped.setdefault(prov, []).append((ip, port, ptype, city, resp))
    for prov in grouped:
        grouped[prov].sort(key=lambda x: x[4])  # 响应时间升序

    total = sum(len(v[:MAX_PER_PROVINCE]) for v in grouped.values())
    print(f"      省份: {list(grouped.keys())}")
    print(f"      有效节点: {total} 个")
    if total == 0:
        print("[error] 无有效节点，保留旧配置", file=sys.stderr)
        return 0

    print("[3/3] 生成 Clash 配置 ...")
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    stamp = now.strftime("%Y-%m-%d %H:%M:%S UTC+8")
    text = build_yaml(grouped, stamp, total)
    with open(OUTPUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"      已写入 {OUTPUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
