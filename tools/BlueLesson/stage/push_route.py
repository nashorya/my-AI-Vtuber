"""Check push hosts on the OBS machine. No platform calls, keys, or system changes."""

import configparser
import json
import os
import queue
import re
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

# OpenBlive Studio, openblive-service/src/live/linkage.rs, OBS_PRIMARY_PUSH_HOST.
DEFAULT_HOST = "live-push.bilivideo.com"
API_HOST = "api.live.bilibili.com"
DEFAULT_URL = "rtmp://" + DEFAULT_HOST + "/live-bvc/"


class RouteError(RuntimeError):
    pass


def trusted_server(url):
    try:
        if (
            not isinstance(url, str)
            or not url.isascii()
            or any(c.isspace() or not c.isprintable() or c in "\\@?#" for c in url)
        ):
            return False
        parsed = urlsplit(url)
        return bool(
            parsed.scheme in ("rtmp", "rtmps")
            and parsed.hostname
            and parsed.hostname.endswith(
                (".bilibili.com", ".bilivideo.com", ".acgvideo.com")
            )
            and re.fullmatch(r"[a-z0-9.-]{1,253}", parsed.hostname)
            and all(
                label
                and len(label) <= 63
                and not label.startswith("-")
                and not label.endswith("-")
                for label in parsed.hostname.split(".")
            )
            and not parsed.netloc.endswith(":")
            and parsed.port != 0
        )
    except ValueError:
        return False


def obs_family():
    """OBS can rename a profile without renaming its directory."""
    base = os.getenv("APPDATA")
    if not base:
        return socket.AF_UNSPEC
    root = Path(base) / "obs-studio" / "basic" / "profiles"
    try:
        paths = list(root.glob("*/basic.ini"))
    except OSError:
        return socket.AF_UNSPEC
    matches = []
    for path in paths:
        config = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            config.read(path, encoding="utf-8-sig")
            profile = config.get("General", "Name", fallback=path.parent.name)
            if profile.strip().casefold() != "show":
                continue
            name = config.get("Output", "IPFamily", fallback="").strip().lower()
        except (configparser.Error, OSError, UnicodeError):
            continue
        matches.append(
            {"ipv4": socket.AF_INET, "ipv6": socket.AF_INET6}.get(
                name, socket.AF_UNSPEC
            )
        )
    return matches[0] if len(matches) == 1 else socket.AF_UNSPEC


def resolve(host, family, timeout=2.2):
    """A stuck Windows resolver cannot hold the open room indefinitely."""
    result = queue.SimpleQueue()

    def lookup():
        try:
            answers = socket.getaddrinfo(host, None, family, socket.SOCK_STREAM)
            result.put(frozenset(a[0] for a in answers))
        except (OSError, ValueError):
            result.put(frozenset())

    threading.Thread(target=lookup, daemon=True).start()
    try:
        return result.get(timeout=timeout)
    except queue.Empty:
        return frozenset()


def family_names(families):
    return " / ".join(
        label
        for af, label in ((socket.AF_INET, "IPv4"), (socket.AF_INET6, "IPv6"))
        if af in families
    )


def check_route(url=None, *, report=True):
    """The default ingress is a hint in auto mode, never the actual assignment."""
    forced = url is not None
    if forced and not trusted_server(url):
        raise RouteError("推流服务器地址格式错误，请检查 OpenBlive 设置。")
    host = urlsplit(url).hostname if forced else DEFAULT_HOST
    family = obs_family()
    if report:
        selected = family_names({family}) or "按系统解析（未检测到单一协议限制）"
        print("OBS 地址协议", selected, flush=True)
    for attempt in range(2):
        if attempt:
            time.sleep(0.35)
        answers = resolve(host, family)
        if answers:
            if report:
                print("本机推流域名解析通过", host, family_names(answers), flush=True)
            return
    if family != socket.AF_UNSPEC:
        any_answers = resolve(host, socket.AF_UNSPEC)
        if any_answers and family not in any_answers:
            raise RouteError(
                f"Windows 可解析 {host} 的 {family_names(any_answers)}，OBS 限制为 {family_names({family})}。请在 OBS 设置 → 高级 → 网络中将 IP 协议改为默认。"
            )
    if forced:
        raise RouteError(
            f"指定推流服务器 {host} 解析失败。请检查 DNS，或关闭 OpenBlive 的强制选线。"
        )
    # A control host can disambiguate a domain-specific outage. Never supply it
    # to OBS, never send a stream key here and never assume an ingest is live.
    if resolve(API_HOST, socket.AF_UNSPEC):
        if report:
            print(
                f"默认入口 {host} 未解析，B 站直播 API 域名可解析。自动选线将核对本场实际地址，尚未验证推流。",
                flush=True,
            )
        return
    raise RouteError(
        f"Windows 未能解析 {host} 和 {API_HOST}。请检查本机 DNS、代理或过滤规则。"
    )


def configured_server(settings):
    # Studio 0.3.1 uses this same pair of defaults when a property is absent.
    if not settings.get("force_custom_push_url", True):
        return None
    return settings.get("custom_push_url", DEFAULT_URL)


def diagnose():
    """Read only local settings. Never open the room."""
    base = Path(os.environ.get("BILILIVE_CONFIG_HOME") or Path.home() / ".openblive")
    try:
        settings = json.loads((base / "app.json").read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            raise TypeError
    except (OSError, ValueError, TypeError):
        raise RouteError(
            "无法读取 OpenBlive 的 app.json，请在 Studio 保存设置。"
        ) from None
    forced = configured_server(settings)
    print("只检查 Windows 域名解析，不申请开播，不发送推流码。")
    if forced is not None:
        print("OpenBlive 已强制使用特定服务器。要允许自动选线，请关闭该开关并保存。")
        check_route(forced)
    else:
        print("OpenBlive 允许自动选线。默认入口仅用于诊断，本场线路以回执为准。")
        check_route()


class StartLog:
    """Inspect only the OBS log bytes appended since this particular start."""

    def __init__(self):
        self.offsets = {}
        for file in self.files():
            try:
                self.offsets[file] = file.stat().st_size
            except OSError:
                pass

    @staticmethod
    def files():
        home = os.getenv("APPDATA")
        if not home:
            return ()
        try:
            logs = Path(home) / "obs-studio" / "logs"
            return sorted(logs.glob("????-??-?? ??-??-??.txt"), reverse=True)[:2]
        except OSError:
            return ()

    def failed_dns(self):
        for file in self.files():
            try:
                with file.open("rb") as f:
                    size = f.seek(0, os.SEEK_END)
                    offset = self.offsets.get(file, 0)
                    f.seek(max(0, offset if offset <= size else 0, size - 131072))
                    if re.search(
                        rb"\bRTMP_Connect\w*[^\r\n]*\b11001\b",
                        f.read(131072),
                        re.IGNORECASE,
                    ):
                        return True
            except OSError:
                pass
        return False
