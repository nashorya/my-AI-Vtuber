"""Standalone, read-only Windows resolver and RTMP reachability diagnostic.

Run with stock Python 3.12. No credential, OBS or OpenBlive access. A socket
to the ingest host is opened and closed without sending application bytes.
"""

import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

PUSH = "live-push.bilivideo.com"
API = "api.live.bilibili.com"
CONTROL = "www.baidu.com"
HOSTS = (PUSH, API, CONTROL)
SERVER = "223.5.5.5"
VIRTUAL = ipaddress.ip_network("198.18.0.0/15")


def kind(ip):
    if ip.is_loopback or ip.is_unspecified:
        return "本地/空地址"
    if ip in VIRTUAL:
        return "代理虚拟地址"
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return "非公网地址"
    return "公网"


def summarize(values):
    ips = list(dict.fromkeys(ipaddress.IPv4Address(i) for i in values))
    if not ips:
        return "无A记录", ()
    public = tuple(str(ip) for ip in ips if kind(ip) == "公网")
    labels = sorted({kind(ip) for ip in ips})
    return f"{'/'.join(labels)}×{len(ips)}", public


def system(host):
    try:
        rows = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
        return summarize([row[4][0] for row in rows])
    except OSError as error:
        code = getattr(error, "winerror", None) or error.errno or 0
        return f"错误{code}", ()


def public_https(host):
    """Verify AliDNS's IP certificate. Never accept redirects or raw output."""
    if host not in HOSTS:
        raise ValueError("fixed diagnostic names only")
    conn = HTTPSConnection(SERVER, timeout=4, context=ssl.create_default_context())
    try:
        conn.request(
            "GET",
            f"/resolve?name={host}&type=A",
            headers={"Accept": "application/dns-json"},
        )
        reply = conn.getresponse()
        if reply.status != 200:
            return f"HTTP {reply.status}", ()
        data = json.loads(reply.read(65536))
        if not isinstance(data, dict) or data.get("Status") != 0:
            return "查询失败", ()
        # Only use A records for the question or a CNAME it points to.
        names = {host}
        records = [item for item in data.get("Answer", []) if isinstance(item, dict)]
        for _ in range(8):
            aliases = {
                str(item.get("data", "")).lower().rstrip(".")
                for item in records
                if item.get("type") == 5
                and str(item.get("name", "")).lower().rstrip(".") in names
            }
            if aliases <= names:
                break
            names.update(aliases)
        return summarize(
            [
                item["data"]
                for item in records
                if item.get("type") == 1
                and str(item.get("name", "")).lower().rstrip(".") in names
            ]
        )
    except ssl.SSLError:
        return "TLS失败", ()
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return "无响应", ()
    finally:
        conn.close()


def dns_query(host, explicit):
    """Check Windows DNS client separately from Winsock, ignoring hosts."""
    if os.name != "nt":
        return "非Windows", ()
    if host not in HOSTS:
        raise ValueError("fixed diagnostic names only")
    exe = (
        Path(os.environ["SystemRoot"])
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    cmd = (
        "$ErrorActionPreference='Stop'; try { Resolve-DnsName -DnsOnly -NoHostsFile -QuickTimeout -Type A -Name "
        + host
    )
    if explicit:
        cmd += " -Server " + SERVER
    cmd += " | ForEach-Object { if ($_.IPAddress) { $_.IPAddress } } } catch { 'ERR_'+($_.FullyQualifiedErrorId -split ',')[0] }"
    try:
        result = subprocess.run(
            [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=7,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return "查询超时", ()
    if result.returncode:
        return "命令不可用", ()
    lines = result.stdout.decode("ascii", "ignore").splitlines()
    if any(line.startswith("ERR_") for line in lines):
        for line in lines:
            for marker, label in (
                ("TIMEOUT", "超时"),
                ("NAME_ERROR", "域名不存在"),
                ("SERVER_FAILURE", "服务器失败"),
                ("NO_RECORDS", "无A记录"),
                ("REFUSED", "拒绝"),
            ):
                if line.startswith("ERR_") and marker in line.upper():
                    return label, ()
        return "查询失败", ()
    return summarize(
        [
            line.strip()
            for line in lines
            if re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", line.strip())
        ]
    )


def local_flags():
    matches = set()
    if os.name == "nt":
        path = Path(os.environ["SystemRoot"]) / "System32" / "drivers" / "etc" / "hosts"
        try:
            with path.open(encoding="utf-8-sig", errors="ignore") as src:
                for line in src:
                    matches.update(
                        set(line.partition("#")[0].lower().split()[1:]).intersection(
                            HOSTS[:2]
                        )
                    )
        except OSError:
            return "无法读取"
    return "存在对应条目" if matches else "未匹配"


def reach(answers):
    """Probe only public IPv4 answers for the single Bilibili RTMP host."""
    good = False
    for value in answers[:2]:
        ip = ipaddress.IPv4Address(value)
        if kind(ip) != "公网":
            continue
        good = True
        try:
            with socket.create_connection((str(ip), 1935), timeout=2):
                return "可连接"
        except OSError:
            continue
    return "未连通" if good else "无公网地址，未测"


def advice(rows, ports, hits):
    primary = rows[PUSH, "系统"]
    api = rows[API, "系统"]
    if hits == "存在对应条目":
        return "hosts 有匹配项，请核对是否把 B 站指向了无效地址。"
    if any("代理虚拟" in rows[n, "系统"][0] for n in HOSTS[:2]):
        return "检测到代理虚拟地址，请核对代理软件的 TUN、Fake-IP 和 B 站直连规则。"
    if primary[1] and ports["系统"] == "可连接":
        return "本机已能解析默认入口并建立 TCP 连接。可以运行启动器 --check-push，实际线路仍要以本场回执为准。"
    if primary[1]:
        return "系统有公网解析结果，但抽测的推流节点未连通。请检查网络和防火墙的 TCP 1935 出站规则。"
    if rows[PUSH, "本机DNS"][1]:
        return "本机 DNS 查询有公网结果，Windows 应用解析失败，请检查代理、DNS 缓存和安全软件的域名过滤。"
    if rows[PUSH, "指定DNS"][1] and ports["加密DNS"] == "可连接":
        return "公共 DNS 查询和推流端口均可用。请核对本机或路由器的 DNS 设置。"
    if ports["加密DNS"] == "可连接":
        return "加密 DNS 与推流端口可用。请检查本机 DNS 服务、代理接管或 DNS 端口限制。"
    if rows[PUSH, "加密DNS"][1]:
        return "加密 DNS 有结果，但抽测的推流节点未连通。需要同时排查 DNS 和 TCP 1935。"
    if rows[CONTROL, "系统"][1] and not api[1]:
        return "对照域名可解析，请检查 B 站相关的 DNS、代理和过滤规则。"
    return "多条查询路径失败，请检查网络和系统代理状态。"


def main():
    print(
        "仅查询公开域名并测试 TCP 1935，不改设置，不开播。约需 5 到 20 秒。", flush=True
    )
    tests = {
        "系统": system,
        "本机DNS": lambda host: dns_query(host, False),
        "指定DNS": lambda host: dns_query(host, True),
        "加密DNS": public_https,
    }
    rows = {}

    def run(host, name):
        try:
            rows[host, name] = tests[name](host)
        except (OSError, TypeError, ValueError, KeyError):
            rows[host, name] = ("无法检测", ())

    tasks = [
        threading.Thread(target=run, args=(host, name), daemon=True)
        for host in HOSTS
        for name in tests
    ]
    for task in tasks:
        task.start()
    until = time.monotonic() + 9
    for task in tasks:
        task.join(max(0, until - time.monotonic()))
    rows = {
        (host, name): rows.get((host, name), ("超时", ()))
        for host in HOSTS
        for name in tests
    }
    print("指定 DNS 和加密 DNS 使用 223.5.5.5，系统列使用本机应用解析。")
    for host in HOSTS:
        print(
            host,
            " | ".join(f"{name} {rows[host, name][0]}" for name in tests),
            flush=True,
        )
    hits = local_flags()
    print("hosts", hits, flush=True)
    ports = {}
    for source in ("系统", "加密DNS"):
        answers = rows[PUSH, source][1]
        if source != "系统" and answers == rows[PUSH, "系统"][1]:
            ports[source] = ports["系统"]
        else:
            ports[source] = reach(answers)
        print(f"RTMP 1935（{source}）{ports[source]}", flush=True)
    print(advice(rows, ports, hits))


if __name__ == "__main__":
    main()
