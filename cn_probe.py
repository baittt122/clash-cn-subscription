#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
国内各省网站访问检测（基于宝塔拨测 t.bt.cn 开放接口，无需验证码/登录）

用法:
    python cn_probe.py [目标URL] [--follow]

    目标URL      可选，默认 https://eqba.shanzhuvvv.top/BOC/
    --follow     可选，跟随 302 跳转（用于确认最终落地页）

依赖:
    pip install websocket-client

输出:
    同目录下 cn_probe_result.json
"""
import json
import subprocess
import ssl
import re
import time
import sys
import os
from collections import Counter, defaultdict

import websocket

TARGET = next((a for a in sys.argv[1:] if not a.startswith("--")),
              "https://eqba.shanzhuvvv.top/BOC/")
FOLLOW = "--follow" in sys.argv
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cn_probe_result.json")

HEADERS = [
    "Content-Type: application/json",
    "Origin: https://t.bt.cn",
    "Referer: https://t.bt.cn/http/",
]


def create_run():
    payload = {
        "probe_type": 1,  # 1 = HTTP/website
        "target": {"url": TARGET},
        "probe_config": {
            "timeout_ms": 10000,
            "follow_redirect": FOLLOW,
            "max_redirects": 5,
        },
    }
    cmd = ["curl", "-k", "--ssl-no-revoke", "-sS", "--max-time", "30",
           "-X", "POST", "https://t.bt.cn/api/v2/probe-runs"]
    for h in HEADERS:
        cmd += ["-H", h]
    cmd += ["--data-raw", json.dumps(payload, separators=(",", ":"))]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return json.loads(r.stdout)


def collect(duration=180):
    rid, ticket = d.get("run_id"), d.get("ticket")
    if not rid or not ticket:
        print("创建任务失败:", json.dumps(d, ensure_ascii=False)[:400])
        raise SystemExit(1)
    print("run_id:", rid)

    url = f"wss://t.bt.cn/probe-runs/{rid}/ws?ticket={ticket}"
    nodes = {}

    def absorb(n):
        # 增量消息用 slot_no 作为节点唯一键
        key = n.get("slot_no") or n.get("node_id") or id(n)
        nodes[key] = n  # 保留最新状态

    try:
        ws = websocket.create_connection(
            url, timeout=120, sslopt={"cert_reqs": ssl.CERT_NONE})
        start = time.time()
        while time.time() - start < duration:
            try:
                raw = ws.recv()
            except Exception:
                break
            if not raw:
                continue
            try:
                m = json.loads(raw)
            except Exception:
                continue
            typ = m.get("type")
            pr = m.get("public_run") or {}
            for n in (pr.get("nodes") or []):
                absorb(n)
            for n in (m.get("node_updates") or []):
                absorb(n)
            if typ == "run_final":
                for n in (pr.get("nodes") or []):
                    absorb(n)
                break
            if typ == "error":
                print("WS 错误:", m.get("message"))
                break
        ws.close()
    except Exception as e:
        print("WS 连接失败:", repr(e)[:150])
    return nodes


def summarize(nodes):
    cn = []
    for n in nodes.values():
        loc = n.get("location") or {}
        if loc.get("country_code") != "CN":
            continue
        status = n.get("status")
        err = (n.get("error") or {}).get("code", "")
        http = n.get("http") or n.get("result") or {}
        hs = n.get("http_status") or n.get("status_code") or http.get("status") or http.get("status_code")
        redirect = http.get("redirect_url") or http.get("location") or ""
        headers = http.get("headers") or ""
        lm = re.search(r"Location:\s*(\S+)", headers, re.I)
        if lm:
            redirect = lm.group(1)
        place = f"{loc.get('province_name', '')}{loc.get('city_name', '')}"
        cn.append({
            "place": place, "status": status, "error": err,
            "http_status": hs, "redirect": redirect,
        })
    return cn


if __name__ == "__main__":
    print("目标:", TARGET, "| 跟随跳转:", FOLLOW)
    d = create_run()
    nodes = collect()
    print("收集节点:", len(nodes))
    cn = summarize(nodes)

    print("国内节点:", len(cn))
    print("状态分布:", dict(Counter(x["status"] for x in cn)))
    print("错误分布:", dict(Counter(x["error"] for x in cn if x["error"])))
    print("HTTP 状态码:", dict(Counter(str(x["http_status"]) for x in cn if x["http_status"] is not None)))
    print("=" * 60)

    byprov = defaultdict(Counter)
    for x in cn:
        prov = re.sub(r"(市|地区|自治州|盟).*", "", x["place"])[:8]
        key = x["status"] + (("/" + x["error"]) if x["error"] else "")
        if x["http_status"] is not None:
            key += "/HTTP" + str(x["http_status"])
        byprov[prov][key] += 1
    for prov in sorted(byprov):
        print(f"{prov}: {dict(byprov[prov])}")

    if FOLLOW:
        redirects = Counter(x["redirect"] for x in cn if x["redirect"])
        print("=" * 60)
        print("跳转目标统计:", dict(redirects))

    json.dump(cn, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("结果已存:", OUT)
