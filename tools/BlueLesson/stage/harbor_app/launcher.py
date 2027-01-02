"""Windows Blue V3 for Bilibili. Default: private checks. --live: one PUBLIC show."""

import argparse
import getpass
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

BASE = "Xiaoshuang-PK-Voice-Win64"
DIGEST = "694c9753c5ef7a417bdeffda9ce1969f70389172dab786f56ab4a91901a49c25"
# 同一套底包的静音版，人声样例全部置零。用它彩排只验画面，不验人声
SILENT_DIGEST = "eea9712ec4ed00deb3bd012c70a7ab715fc29e6618eae37565da349752daf50c"
RENDER = [
    "numpy==2.5.5",
    "Pillow==13.0.0",
    "pygame==2.6.1",
    "PyOpenGL==4.0.0",
    "imageio-ffmpeg==0.6.0",
]


def remember(installed, src):
    """底包整包校验通过后，记下每个文件的散列，以后启动不用再找 ZIP。"""
    with zipfile.ZipFile(src) as z:
        files = {
            n: hashlib.sha256(z.read(n)).hexdigest()
            for n in z.namelist()
            if not n.endswith("/")
        }
    tmp = installed / "kit-files.tmp"
    tmp.write_text(json.dumps(files), encoding="utf-8")
    tmp.replace(installed / "kit-files.json")


def unpack(root):
    installed = root / "XS-Voice-Local"
    if (installed / "kit").is_dir():
        digest_path = Path(__file__).with_name("kit.json")
        if not digest_path.exists():
            digest_path = installed / "kit-files.json"
        if digest_path.exists():
            for name, digest in json.loads(
                digest_path.read_text(encoding="utf-8")
            ).items():
                path = installed / "kit" / name
                if not path.is_file():
                    raise SystemExit("直播包缺少文件 " + name)
                with path.open("rb") as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                        raise SystemExit("直播包文件不匹配 " + name)
            return installed
    beside = os.getenv("XS_KIT_HOME")
    paths = [
        *([Path(beside) / (BASE + ".zip")] if beside else []),
        root / (BASE + ".zip"),
        root / "Downloads" / (BASE + ".zip"),
        Path.cwd() / (BASE + ".zip"),
        root / "PK-Win64.zip",
    ]
    src = next((p for p in paths if p.is_file()), None)
    if not src:
        src = root / (BASE + ".zip")
        print("未找到完整包，从你服务器下载到", src, flush=True)
        with tempfile.TemporaryDirectory(dir=root) as t:
            tmp = Path(t) / "download.zip"
            subprocess.run(
                ["scp", "my-ai-wife:/root/" + BASE + ".zip", str(tmp)],
                check=True,
            )
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != DIGEST:
                raise SystemExit("完整包校验失败，已停止。")
            tmp.rename(src)
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() not in (DIGEST, SILENT_DIGEST):
            raise SystemExit(
                "底包校验失败，请重新拷贝 " + BASE + ".zip。"
            )
    kit = root / "XS-Voice-Local"
    kit.mkdir(exist_ok=True)
    if (kit / "kit").exists():
        with zipfile.ZipFile(src) as z:
            for item in z.infolist():
                path = kit / "kit" / item.filename
                if item.is_dir():
                    continue
                if (
                    not path.is_file()
                    or path.stat().st_size != item.file_size
                    or path.read_bytes() != z.read(item)
                ):
                    raise SystemExit(
                        "Installed file changed: "
                        + item.filename
                        + ". Please rename the kit directory and retry."
                    )
        remember(kit, src)
        return kit
    folder = kit / "kit"
    with zipfile.ZipFile(src) as z:
        z.extractall(folder)
    remember(kit, src)
    return kit


ATLAS_SCRIPT = """
import sys
from pathlib import Path
from PIL import Image
source, target = map(Path, sys.argv[1:])
image = Image.open(source).convert("RGBA")
assert image.size == (8192, 8192)
tmp = target.with_suffix(".tmp")
image.resize((4096, 4096), Image.Resampling.LANCZOS).save(tmp, "WEBP", quality=92, method=4)
tmp.replace(target)
"""


def prepare_atlas(kit, root, folder, py):
    """皮套贴图不随公开构建分发，第一次运行时从本机底包缩小得到。"""
    target = folder / "web_scene" / "atlas.webp"
    if target.exists():
        return
    made = root / "atlas-4096-v1.webp"
    if not made.is_file():
        print("第一次运行，正在准备小双的贴图…", flush=True)
        py("-c", ATLAS_SCRIPT, str(kit / "Ready/Blue-R15-HD.8192/texture_00.png"), str(made))
    shutil.copyfile(made, target)


def locate():
    override = os.getenv("BLUE_CUBISM_CORE")
    if override:
        path = Path(override)
        if path.is_absolute() and path.is_file():
            return path
        raise SystemExit(
            "BLUE_CUBISM_CORE must point at your licensed 64-bit Live2DCubismCore.dll."
        )
    for parent in [
        Path(r"D:\SteamLibrary"),
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"E:\SteamLibrary"),
    ]:
        folder = parent / "steamapps/common/VTube Studio/VTube Studio_Data/Plugins"
        for name in ("x86_64/Live2DCubismCore.dll", "Live2DCubismCore.dll"):
            path = folder / name
            if path.is_file():
                return path
    return None


def _account_number(name):
    value = os.getenv(name, "")
    if (0 < len(value) <= 20 and value.isascii() and value.isdecimal()
            and not value.startswith("0") and int(value) < 2**64):
        return int(value)
    return None


ROOM = _account_number("STAGE_BILI_ROOM_ID")
OWNER = _account_number("STAGE_BILI_OWNER_UID")


def require_identity():
    if ROOM is None or OWNER is None:
        raise SystemExit("请先在本机设置 STAGE_BILI_ROOM_ID 和 STAGE_BILI_OWNER_UID，未连接直播间。")


AREAS = {"互动绘画": 627, "虚拟聊天": 371, "单机游戏": 745}


WS_PACKAGE = "websockets==17.4"
LOCAL_WS = ("127.0.0.1", 12450)


def ensure_danmu(token):
    """Check OpenBlive locally. Only session.get and, if needed, danmu.start."""
    import socket
    import uuid

    from websockets.exceptions import InvalidStatus, WebSocketException
    from websockets.sync.client import connect

    require_identity()
    if not token.isascii() or not token.isprintable() or not token.strip():
        raise SystemExit("请使用非空英文或数字鉴权 Token，不能包含换行。")
    try:
        # Preconnect to loopback to prevent forwarding the token via proxies or redirects.
        with (
            socket.create_connection(LOCAL_WS, timeout=5) as raw,
            connect(
                "ws://127.0.0.1:12450/ws",
                sock=raw,
                proxy=None,
                additional_headers={"x-openblive-token": token},
                open_timeout=6,
                close_timeout=1,
                max_size=1048576,
            ) as ws,
        ):

            def request(action):
                req_id = uuid.uuid4().hex
                ws.send(json.dumps({"action": action, "id": req_id, "params": {}}))
                end = time.monotonic() + 8
                while (remaining := end - time.monotonic()) > 0:
                    frame = json.loads(ws.recv(timeout=remaining))
                    if not isinstance(frame, dict) or frame.get("id") != req_id:
                        continue
                    if frame.get("ok") is not True or not isinstance(
                        frame.get("result"), dict
                    ):
                        raise SystemExit(
                            "OpenBlive 未确认 "
                            + action
                            + "，请检查 Studio 登录和版本。"
                        )
                    return frame["result"]
                raise TimeoutError

            def status():
                data = request("session.get")
                session = data.get("session")
                if not isinstance(session, dict) or str(
                    session.get("room_id", "")
                ).strip() != str(ROOM):
                    raise SystemExit(
                        f"OpenBlive 尚未登录房间 {ROOM} 的主播账号。请在「账户管理」里切换。"
                    )
                uid = session.get("uid")
                if uid is not None and str(uid) != str(OWNER):
                    raise SystemExit("OpenBlive 当前主播账号不匹配，已停止。")
                running = data.get("danmu_running")
                if type(running) is not bool or (not running and uid is None):
                    raise SystemExit("该服务未提供所需的 OpenBlive Studio 会话信息。")
                return running

            try:
                if not status():
                    print("已核对主播和房间，正在启动弹幕监听。")
                    request("danmu.start")
                    if not status():
                        raise SystemExit(
                            "OpenBlive 还未开始监听，请检查本机登录状态后重试。"
                        )
                print(f"OpenBlive 已确认房间 {ROOM} 的弹幕监听已启动。")
            except SystemExit:
                ws.close()
                raise
    except InvalidStatus as e:
        if e.response.status_code in (401, 403):
            raise SystemExit(
                "鉴权失败。输入 Studio「系统设置」的鉴权 Token。"
            ) from None
        raise SystemExit("本机 12450 端口的服务未接受 OpenBlive /ws 连接。") from None
    except ConnectionRefusedError:
        raise SystemExit(
            "未连接上 127.0.0.1:12450。请打开 OpenBlive Studio，在「系统设置 → EXTERNAL WS SERVER」启用外部 WS 服务并保存全部设置。"
        ) from None
    except (TimeoutError, OSError, ValueError, WebSocketException):
        raise SystemExit(
            "本机服务未返回有效的 OpenBlive Studio 会话，请检查版本、监听地址和登录状态。"
        ) from None


OBS_MENU = "OBS Studio → 工具 → WebSocket 服务器设置"


def obs_endpoint():
    """Use only the local port and enable flag. No password is imported from OBS."""
    port = os.getenv("HER_OBS_PORT")
    if port:
        if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise SystemExit("HER_OBS_PORT 必须是 1 至 65535 的端口号。")
        return int(port), None, "HER_OBS_PORT"
    if base := os.getenv("APPDATA"):
        config = (
            Path(base)
            / "obs-studio"
            / "plugin_config"
            / "obs-websocket"
            / "config.json"
        )
        try:
            settings = json.loads(config.read_text(encoding="utf-8-sig"))
            if isinstance(settings, dict):
                number = settings.get("server_port", 4455)
                if type(number) is int and 1 <= number <= 65535:
                    return number, settings.get("server_enabled"), "OBS 配置"
        except (OSError, ValueError):
            pass
    return 4455, None, "默认端口"


def obs_read(ws, op):
    msg = json.loads(ws.recv(timeout=6))
    if (
        not isinstance(msg, dict)
        or msg.get("op") != op
        or not isinstance(msg.get("d"), dict)
    ):
        raise SystemExit(
            "端口有响应，但接口格式不匹配。请核对 OBS WebSocket 5.x 的端口。"
        )
    return msg["d"]


def obs_info(ws):
    """Only query basic status. Never select scenes, change settings or start outputs."""
    import uuid

    def query(kind, **args):
        request = uuid.uuid4().hex
        ws.send(
            json.dumps(
                {
                    "op": 6,
                    "d": {
                        "requestType": kind,
                        "requestId": request,
                        "requestData": args,
                    },
                }
            )
        )
        data = obs_read(ws, 7)
        if (
            data.get("requestId") != request
            or data.get("requestType") != kind
            or data.get("requestStatus", {}).get("result") is not True
        ):
            raise SystemExit("OBS 未确认只读检查 " + kind + "。请保持 OBS 打开。")
        return data.get("responseData", {})

    version = query("GetVersion")["obsVersion"]
    print("OBS WebSocket 已连接并通过身份验证，OBS 版本", version)
    errors = []
    stream = query("GetStreamStatus")
    if stream["outputActive"] or stream["outputReconnecting"]:
        raise SystemExit("OBS 已在推流或重连。没有接管本场，请勿重复启动。")
    if query("GetRecordStatus")["outputActive"]:
        raise SystemExit("OBS 正在录制，请等现有录制完成。")
    profiles = query("GetProfileList")
    collections = query("GetSceneCollectionList")
    if profiles["currentProfileName"] != "Show":
        errors.append(
            "顶栏「配置文件」选择已有的 Show"
            if "Show" in profiles.get("profiles", [])
            else "顶栏「配置文件 → 新建」，名称填 Show"
        )
    if collections["currentSceneCollectionName"] != "Rehearsal":
        errors.append(
            "顶栏「场景集合」选择已有的 Rehearsal"
            if "Rehearsal" in collections.get("sceneCollections", [])
            else "顶栏「场景集合 → 新建」，名称填 Rehearsal"
        )
    if not errors:
        if any(device is not None for device in query("GetSpecialInputs").values()):
            errors.append("「设置 → 音频 → 全局音频设备」全部设为禁用")
        video = query("GetVideoSettings")
        if (video["baseWidth"], video["baseHeight"]) != (1280, 720):
            errors.append("「设置 → 视频」把基础画布设为 1280×720")
        scenes = {s["sceneName"] for s in query("GetSceneList")["scenes"]}
        if "Xiaoshuang" not in scenes:
            errors.append("首次使用时，把 Rehearsal 中唯一的空场景改名为 Xiaoshuang")
        elif query("GetSceneItemList", sceneName="Xiaoshuang")["sceneItems"]:
            errors.append("Xiaoshuang 场景需要为空，不要添加桌面或摄像头捕获")
        if (
            scenes
            - {
                "Xiaoshuang",
                "XS-杂谈",
                "XS-画画",
                "XS-游戏",
                "XS-猜画",
                "XS-锐评",
                "XS-休息",
                "XS-告别",
            }
            and "Xiaoshuang" in scenes
        ):
            errors.append("Rehearsal 里有额外场景，请切换到专用场景集合，保留原有作品")
    if errors:
        raise SystemExit("OBS 连接正常。请调整以下设置\n- " + "\n- ".join(errors))
    print("Show / Rehearsal / Xiaoshuang 基础检查通过。")


def check_obs_connection():
    import base64
    import socket

    from websockets.exceptions import (
        ConnectionClosed,
        InvalidStatus,
        WebSocketException,
    )
    from websockets.sync.client import connect

    def digest(s):
        return base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode(
            "ascii"
        )

    port, enabled, source = obs_endpoint()
    endpoint = f"127.0.0.1:{port}"
    print(f"正在检查本机 OBS {endpoint}（{source}）", flush=True)
    phase = "连接"
    try:
        with (
            socket.create_connection(("127.0.0.1", port), timeout=4) as raw,
            connect(
                f"ws://{endpoint}",
                sock=raw,
                proxy=None,
                open_timeout=5,
                close_timeout=1,
                max_size=1048576,
            ) as ws,
        ):
            try:
                phase = "握手"
                hello = obs_read(ws, 0)
                if hello.get("rpcVersion") != 1:
                    raise SystemExit(
                        "WebSocket 协议版本不匹配，请检查 OBS 28 或更新版自带的 WebSocket 5.x。"
                    )
                auth = hello.get("authentication")
                if not isinstance(auth, dict):
                    raise SystemExit(
                        f"OBS 已连接，请在「{OBS_MENU}」勾选「启用身份验证」并应用。"
                    )
                phase = "身份验证"
                password = os.getenv("HER_OBS_PASSWORD") or getpass.getpass(
                    "OBS WebSocket 密码（输入不显示）> "
                )
                if not password:
                    raise SystemExit(
                        f"缺少 OBS 密码，请在「{OBS_MENU} → 显示连接信息」查看。"
                    )
                proof = digest(digest(password + auth["salt"]) + auth["challenge"])
                ws.send(
                    json.dumps(
                        {
                            "op": 1,
                            "d": {
                                "rpcVersion": 1,
                                "authentication": proof,
                                "eventSubscriptions": 0,
                            },
                        }
                    )
                )
                obs_read(ws, 2)
                phase = "读取设置"
                obs_info(ws)
            except SystemExit:
                ws.close()
                raise
    except ConnectionRefusedError:
        hint = (
            "OBS 配置中 WebSocket 服务器未启用。"
            if enabled is False
            else "请确认 OBS Studio 正在运行。"
        )
        raise SystemExit(
            f"{endpoint} 拒绝连接，尚未验证密码。{hint}\n请到「{OBS_MENU}」启用服务器和身份验证，确认端口 {port} 并点击应用。"
        ) from None
    except ConnectionClosed as e:
        if e.rcvd is not None and e.rcvd.code == 4009:
            raise SystemExit(
                f"OBS 拒绝了密码。请在「{OBS_MENU} → 显示连接信息」查看服务器密码。OpenBlive 的 Token 另填。"
            ) from None
        raise SystemExit(f"OBS 在{phase}时断开，请核对 OBS 端口和本机服务。") from None
    except InvalidStatus as e:
        raise SystemExit(
            f"{endpoint} 未接受 WebSocket 握手 (HTTP {e.response.status_code})，请核对 OBS 端口。"
        ) from None
    except TimeoutError:
        raise SystemExit(
            f"本机 OBS {endpoint} {phase}超时。请核对端口、服务状态。"
        ) from None
    except (
        WebSocketException,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        raise SystemExit(
            f"本机 OBS {endpoint} {phase}未成功。请检查 OBS WebSocket 5.x 的服务和端口。"
        ) from None
    return str(port), password


def danmu_only(inside_venv, obs_only=False):
    if inside_venv:
        if not sys.stdin.isatty():
            raise SystemExit("请直接在 Windows PowerShell 中运行。")
        if obs_only:
            check_obs_connection()
            print("OBS 只读检查结束，未修改设置或开播。")
            return
        token = os.getenv("HER_OPENBLIVE_TOKEN") or getpass.getpass(
            "OpenBlive 鉴权 Token（输入不显示）> "
        )
        ensure_danmu(token)
        print("弹幕检查完成。没有执行开播、推流或发言操作。")
        return
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("请用 Windows x64 的 Python 3.12 运行。")
    root = Path.home() / "XS-Voice-Local"
    root.mkdir(exist_ok=True)
    python = root / ".venv/Scripts/python.exe"
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("HER_", "BILIBILIVE_", "PYTHON", "BLUE_"))
    }
    if not python.exists():
        subprocess.run(
            [sys.executable, "-m", "venv", str(root / ".venv")], env=env, check=True
        )
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--only-binary=:all:",
            "-q",
            WS_PACKAGE,
        ],
        env=env,
        check=True,
    )
    for key in (
        ("HER_OBS_PORT", "HER_OBS_PASSWORD") if obs_only else ("HER_OPENBLIVE_TOKEN",)
    ):
        if os.getenv(key):
            env[key] = os.environ[key]
    subprocess.run(
        [
            str(python),
            "-X",
            "utf8",
            "-u",
            str(Path(__file__).resolve()),
            "--obs" if obs_only else "--danmu",
            "--inside",
        ],
        env=env,
        check=True,
    )


# Keep the original checksum-verified ZIP and its extracted files untouched.
# Apply the same change as tools/BlueLesson/blue_mesh.py in a private import directory.
ORDER_COMPAT = '''def render_order_api(sdk):
    """Cubism 6 uses a unified array. Blue R15 has only drawable entries."""
    for name in ("RenderOrders", "DrawableRenderOrders"):
        if hasattr(sdk, "csmGet" + name):
            return name
    # DrawableDrawOrders are authoring values, not resolved rendering indices.
    raise RuntimeError(
        "Cubism Core 缺少 csmGetRenderOrders 和 csmGetDrawableRenderOrders，"
        "请检查 BLUE_CUBISM_CORE 指向的 64 位库。"
    )


'''
ORIGINAL_MESH = "5e085fc66fa7ba169b22c15a349ee13f8b6d62ee2fc83c432778d4966a906020"
FIXED_MESH = "1a1bb91632b6be5cb91b2c6d9458ed3d21ead1e7992c4e65b48ce7ec5b2f7d7d"


PUSH_MODULE = r'''"""Check push hosts on the OBS machine. No platform calls, keys, or system changes."""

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
'''

STUDIO_MODULE = r'''"""Single-show control over OpenBlive Studio's authenticated local WS v1.

The application owns Bilibili authentication. Only an armed local stage can
claim one live.start. No cookies, stream keys or raw replies belong in reports.
"""

import json
import os
import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from bili_room import BiliRoom, RoomError, _destination
from push_route import (
    DEFAULT_HOST,
    RouteError,
    check_route,
    configured_server,
    obs_family,
    resolve,
    trusted_server,
)

AREA_NAMES = {
    371: ("虚拟主播", "虚拟日常"),
    627: ("生活", "手工绘画"),
    745: ("虚拟主播", "虚拟Gamer"),
}
READ_ONLY = {"session.get", "live.status.sync", "profile.sync"}
WRITES = {"profile.area.update", "live.start", "live.stop"}


def studio_error(action, error):
    """Only display known diagnostics. Studio may include URLs or credentials."""
    error = error if isinstance(error, dict) else {}
    message = error.get("message")
    code = error.get("code")
    message = message.strip() if isinstance(message, str) else ""
    if message in {
        "i18n.common.login_expired_relogin",
        "i18n.common.not_logged_in",
        "i18n.account.error.local_credential_empty",
        "i18n.live.error.csrf_missing",
    } or code in (-101, -111):
        hint = "主播登录失效或不完整，请在 Studio 的账户管理里重新登录。"
    elif message == "i18n.live.face_auth_required" or code in (60024, 60043, 13660024):
        hint = "B 站要求本人验证，请查看 Studio 和 B 站官方客户端。"
    elif message == "i18n.live.error.update_title_failed":
        hint = "Studio 开播前提交当前标题失败，请在直播控制中检查标题和审核状态。"
    elif message in ("invalid partition", "i18n.live.error.update_area_failed"):
        hint = "分区不可用或更新失败，请在 Studio 里核对当前分区。"
    elif message == "i18n.live.error.room_id_missing":
        hint = "Studio 没有获取到当前主播的房间号。"
    elif message in (
        "i18n.live.error.srt_unavailable",
        "i18n.live.error.start_linkage_failed_with_rollback",
    ):
        hint = "请在 Studio 检查 RTMP 设置、联动设置和房间状态。"
    elif code in (-412, 412, -509, 429):
        hint = "平台限制了请求，请在 Studio 查看提示，勿连续重试。"
    elif type(code) is int and -99999999 <= code <= 99999999:
        hint = f"平台返回码 {code}，请查看 Studio 的直播控制和日志。"
    elif code == "ACTION_FAILED":
        hint = "Studio 返回 ACTION_FAILED，请在 Studio 日志中核对该操作的具体原因。"
    else:
        hint = "回执不完整，请在 Studio 核对当前房间。"
    return RoomError(f"OpenBlive 未确认 {action}。{hint}")


def check_studio_settings():
    base = Path(os.environ.get("BILILIVE_CONFIG_HOME") or Path.home() / ".openblive")
    try:
        settings = json.loads((base / "app.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise RoomError(
            "找不到 OpenBlive Studio 0.3.1 的 app.json。请在系统设置保存全部设置。"
        ) from None
    if (
        not isinstance(settings, dict)
        or settings.get("live_control_mode") != "none"
        or settings.get("obs_ws_enabled")
        or any(
            str(settings.get(k, "")).strip()
            for k in ("on_live_start_command", "on_live_stop_command")
        )
    ):
        raise RoomError(
            "OpenBlive 系统设置请选择「不进行联动」，关闭 OBS 联动及开停播命令并保存。"
        )
    if settings.get("prefer_stream_protocol", "rtmp") != "rtmp":
        raise RoomError("OpenBlive 系统设置的推流协议偏好请选择「RTMP 默认」并保存。")
    server = configured_server(settings)
    if server is not None and not trusted_server(server):
        raise RoomError("请关闭 OpenBlive 的「强制使用特定服务器推流」并保存。")
    return server


def check_network(forced, *, report=False):
    try:
        check_route(forced, report=report)
    except RouteError as error:
        raise RoomError(f"{error} 未申请开播。") from None


def select_endpoint(stream, forced=None, cancelled=lambda: False):
    """Only pair a validated server with the code supplied for that route."""
    primary = _destination({"rtmp": stream.get("rtmp1")})
    if not trusted_server(primary[0]):
        raise RoomError("Studio 未返回有效的 B 站 RTMP 地址。")
    url = urlsplit(primary[0])
    if forced and url.hostname != urlsplit(forced).hostname:
        raise RoomError("Studio 返回的线路与强制推流设置不一致，请检查 OpenBlive。")
    routes = [(primary, "本场首选")]
    seen = {url.hostname}
    if not forced:
        endpoints = stream.get("endpoints")
        if isinstance(endpoints, list):
            for item in endpoints[:12]:
                if not isinstance(item, dict) or item.get("protocol") != "rtmp":
                    continue
                try:
                    alt = _destination({"rtmp": item})
                except RoomError:
                    continue
                if not trusted_server(alt[0]):
                    continue
                other = urlsplit(alt[0])
                if other.hostname in seen or other.scheme != url.scheme:
                    continue
                routes.append((alt, "本场备用"))
                seen.add(other.hostname)
                if len(routes) == 3:
                    break
        # Match the Studio linkage fallback for Bilibili's standard RTMP app.
        # Never downgrade TLS, repurpose a custom app, or reuse any earlier key.
        if (
            DEFAULT_HOST not in seen
            and url.scheme == "rtmp"
            and url.path.rstrip("/") == "/live-bvc"
        ):
            routes.append(
                (
                    (url._replace(netloc=DEFAULT_HOST).geturl(), primary[1]),
                    "OpenBlive 默认",
                )
            )
    family = obs_family()
    deadline = time.monotonic() + 7
    for attempt in range(2):
        if attempt:
            time.sleep(0.35)
        for (server, code), label in routes:
            if cancelled():
                raise RoomError("本场已取消")
            remaining = deadline - time.monotonic()
            if remaining < 0.1:
                break
            host = urlsplit(server).hostname
            if resolve(host, family, min(1.6, remaining)):
                print(f"推流地址解析成功，使用{label}线路 {host}。", flush=True)
                return server, code
            print(
                f"{label}线路 {host} 暂时无法解析，检查备用线路或重试解析。", flush=True
            )
    raise RoomError("本场推流域名解析失败（DNS），未向 OBS 发送推流指令。")


def call_studio(action, params=None):
    """No redirects, proxies, retries or arbitrary RPC calls."""
    from websockets.sync.client import connect

    if action not in READ_ONLY | WRITES:
        raise RoomError("不支持的 Studio 操作")
    token = os.environ.get("HER_OPENBLIVE_TOKEN")
    if not token:
        raise RoomError("OpenBlive 本机鉴权尚未设置")
    try:
        request_id = uuid.uuid4().hex
        with (
            socket.create_connection(("127.0.0.1", 12450), timeout=4) as raw,
            connect(
                "ws://127.0.0.1:12450/ws",
                sock=raw,
                proxy=None,
                additional_headers={"x-openblive-token": token},
                max_size=12 * 1024 * 1024,
                open_timeout=5,
                close_timeout=1,
            ) as ws,
        ):
            ws.send(
                json.dumps({"id": request_id, "action": action, "params": params or {}})
            )
            deadline = time.monotonic() + (
                12 if action in {"session.get", "live.status.sync"} else 35
            )
            while (left := deadline - time.monotonic()) > 0:
                message = json.loads(ws.recv(timeout=left))
                if not isinstance(message, dict) or message.get("id") != request_id:
                    continue
                result = message.get("result")
                if message.get("ok") is not True or not isinstance(result, dict):
                    raise studio_error(action, message.get("error"))
                if action in {"session.get", "live.status.sync"}:
                    return result
                code = result.get("code")
                if type(code) is not int or code != 0:
                    raise studio_error(
                        action, {"code": code, "message": result.get("msg")}
                    )
                if not isinstance(result.get("data"), dict):
                    raise studio_error(action, None)
                return result["data"]
            raise TimeoutError
    except RoomError:
        raise
    except Exception:  # noqa: BLE001 - Never print WS messages, session data or endpoints.
        raise RoomError(f"OpenBlive {action} 通信未获确认，没有重发请求。") from None


def live_stamp(value):
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    if type(value) is int:
        return value
    try:
        local = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        if local.year >= 2000:
            return int(local.replace(tzinfo=timezone(timedelta(hours=8))).timestamp())
    except (TypeError, ValueError):
        pass
    return 0


def identity(data):
    return tuple(
        v.strip() if isinstance(v, str) else ""
        for v in (data.get("live_key"), data.get("sub_session_key"))
    )


class StudioRoom:
    """Serialized by AirSession. Never adopt a pre-existing or replaced show."""

    def __init__(self, room_id, uid, areas):
        self.room_id, self.uid, self.areas = room_id, uid, areas
        self._session = None
        self._area_id = None
        self._uncertain = self._attempted = self._closing = False
        self.claim = None
        self.cancelled = lambda: False

    def _who(self, s):
        if (
            not isinstance(s, dict)
            or s.get("uid") != self.uid
            or str(s.get("room_id")) != str(self.room_id)
        ):
            raise RoomError(
                f"Studio 当前账号或房间不匹配，需要 UID {self.uid} 和房间 {self.room_id}。"
            )

    def _local(self, monitor=True):
        info = call_studio("session.get")
        self._who(info.get("session"))
        if monitor and info.get("danmu_running") is not True:
            raise RoomError("弹幕监听已停止，请检查 OpenBlive。")
        return info["session"]

    def _sync(self, after=0):
        # Studio can return cached local state for 15s after a transition.
        # Only accept a newer, confirmed remote sync. Never repeat a mutation.
        for i in range(6 if after else 1):
            if after and time.time() < after + 1:
                time.sleep(min(1.05, after + 1.02 - time.time()))
            if i:
                time.sleep(0.7)
            before = int(time.time())
            s = call_studio("live.status.sync")
            self._who(s)
            when = s.get("last_sync_at")
            if s.get("error_code") or s.get("from_cache") is not False:
                raise RoomError("Studio 未能从 B 站同步房间状态，已拒绝缓存结果。")
            if (
                type(when) is not int
                or when < before - 1
                or when > time.time() + 2
                or when <= after
            ):
                continue
            status = s.get("live_status")
            if (
                type(status) is not int
                or status not in (0, 1)
                or s.get("is_live") is not bool(status)
            ):
                raise RoomError("房间状态不确定或正在轮播。")
            if s.get("is_hidden") or s.get("is_locked"):
                raise RoomError("直播间当前不可用。")
            return s
        raise RoomError("没有取得新的 B 站房间状态，请在 Studio 核对。")

    def _offline(self):
        local = self._local()
        if local.get("is_live") or local.get("live_status") not in (0, None):
            raise RoomError("Studio 显示已在播或轮播，未接管。")
        remote = self._sync()
        if remote["is_live"] or any(identity(remote)):
            raise RoomError("房间已有活动场次，不会重复开播。")

    def _profile(self, opening=True):
        data = call_studio("profile.sync")
        if (
            data.get("from_cache") is not False
            or not isinstance(data.get("title"), str)
            or type(data.get("area_id")) is not int
        ):
            raise RoomError("Studio 没有取得实时标题及分区，请核对直播控制页面。")
        if opening:
            # OpenBlive 0.3.1 itself submits the saved title on live.start.
            # Never let a stale draft replace the title read back from Bilibili.
            state = data.get("profile_state")
            title = state.get("title") if isinstance(state, dict) else None
            if not data["title"].strip():
                raise RoomError(
                    "直播间标题为空，请先在 Studio 直播控制中设置标题并确认生效。"
                )
            if not isinstance(title, dict):
                raise RoomError(
                    "Studio 未返回标题同步状态，请在直播控制中同步房间资料。"
                )
            if title.get("review") != "none":
                raise RoomError("Studio 的标题审核状态尚未确认，请在直播控制中检查。")
            if (
                title.get("transport") != "synced"
                or title.get("submitted") != data["title"]
                or title.get("effective") != data["title"]
            ):
                raise RoomError(
                    "Studio 保存的标题与 B 站当前标题不一致，请在直播控制中同步为当前生效标题。"
                )
        return data

    def preflight(self):
        forced = check_studio_settings()
        check_network(forced, report=True)
        if forced:
            print("OpenBlive 正在强制使用特定服务器，本场只使用指定线路。")
        self._offline()
        self._profile()
        self._local()
        print("本场沿用 B 站已生效的标题。小双的节目名仅用于本场编排。")

    def _armed(self):
        if (
            self.claim is None
            or os.getenv("HER_AIR_ARMED") != "one-show"
            or os.getenv("HER_ROOM") != str(self.room_id)
        ):
            raise RoomError("没有本机单场开播授权。")

    def _owned(self, allow_off=False):
        if self._session is None:
            raise RoomError("没有可核实的本场标识。")
        self._local(monitor=False)
        s = self._sync()
        if allow_off and not s["is_live"]:
            return None
        if (
            not s["is_live"]
            or (live_stamp(s.get("live_time")), identity(s)) != self._session
        ):
            raise RoomError("房间场次已变化，不会控制其他场次。")
        return s

    def _set_area(self, area_id, opening):
        self._armed()
        if not opening and area_id == self._area_id:
            return
        if self.cancelled():
            raise RoomError("本场已取消")
        current = self._profile(opening)
        if current["area_id"] != area_id:
            if opening:
                self._offline()
            else:
                self._owned()
            if self.cancelled():
                raise RoomError("本场已取消")
            parent, child = AREA_NAMES[area_id]
            reply = call_studio(
                "profile.area.update", {"parent": parent, "child": child}
            )
            if reply.get("area_id") != area_id:
                raise RoomError("Studio 未确认目标分区。")
            for i in range(3):
                if i:
                    time.sleep(1)
                current = self._profile(opening)
                if current["area_id"] == area_id:
                    break
            else:
                raise RoomError("目标分区还未生效，请在 Studio 中核对分区。")
        self._area_id = area_id

    def start(self, title, category):
        self._armed()
        if self._attempted:
            raise RoomError("本次开播请求已使用。")
        meta = BiliRoom._metadata(self, title, category)
        forced = check_studio_settings()
        check_network(forced)
        self._offline()
        self._set_area(meta["area_id"], True)
        if forced != check_studio_settings():
            raise RoomError("检查期间 OpenBlive 的推流线路设置已变化，请重新检查。")
        self._offline()
        if self.cancelled():
            raise RoomError("本场已取消")
        self.claim()
        self._attempted = self._uncertain = True
        requested = int(time.time())
        result = call_studio("live.start")
        issued = result.get("session")
        self._who(issued)
        stream = result.get("stream_info")
        if (
            not isinstance(stream, dict)
            or issued.get("is_live") is not True
            or not any(identity(stream))
            or identity(stream) != identity(issued)
        ):
            raise RoomError("Studio 未返回可核实的新场次标识。请核对房间，勿重复开播。")
        synced = self._sync(after=int(time.time()))
        stamp = live_stamp(synced.get("live_time"))
        if (
            not synced["is_live"]
            or identity(synced) != identity(stream)
            or not requested - 5 <= stamp <= time.time() + 5
        ):
            raise RoomError("无法核实新场次的开始时间和归属，请人工检查 Studio。")
        self._session = (stamp, identity(synced))
        self._uncertain = False
        try:
            return select_endpoint(stream, forced, self.cancelled)
        except RoomError:
            self.stop()
            raise

    def check(self):
        self._owned()
        return True

    def update(self, title, category):
        if self._closing:
            raise RoomError("本场已结束。")
        self._owned()
        meta = BiliRoom._metadata(self, title, category)
        self._set_area(meta["area_id"], False)
        return self.check()

    def stop(self):
        if self._session is None:
            # An ambiguous opening error is propagated by start. Do not mask it
            # with a second exception or take over a room we cannot prove we own.
            return True
        self._armed()
        if self._owned(allow_off=True) is not None and not self._closing:
            check_studio_settings()
            self._closing = True
            receipt = call_studio("live.stop")
            if (
                receipt.get("live_stopped") is not True
                or receipt.get("session_consistent") is not True
            ):
                raise RoomError("Studio 未确认本场下播，请立刻检查房间状态。")
            self._who(receipt.get("session"))
        for _ in range(2):
            if self._sync(after=int(time.time()))["is_live"]:
                raise RoomError("房间仍在播，需要人工确认。")
        self._session = None
        return True
'''


def install_renderer(kit, folder):
    data = (kit / "renderer/blue_mesh.py").read_bytes()
    if hashlib.sha256(data).hexdigest() != ORIGINAL_MESH:
        raise SystemExit("Blue 渲染器与这版完整包不一致，未修改本机文件。")
    patched = data.replace(
        b"class Geometry:", ORDER_COMPAT.encode("utf-8") + b"class Geometry:", 1
    ).replace(b"array('RenderOrders',I,n)", b"array(render_order_api(sdk),I,n)", 1)
    if hashlib.sha256(patched).hexdigest() != FIXED_MESH:
        raise SystemExit("Blue 兼容模块校验失败，已停止。")
    with (folder / "blue_mesh.py").open("xb") as f:
        f.write(patched)


def blue_check():
    from blue_mesh import MESH_REVISION, render_order_api, render_pose
    from motion import Blue
    from PIL import Image, ImageChops
    from study import controls

    actor = Blue("Ready")
    try:
        geo = actor.glmodel.model
        if sorted(geo.order.tolist()) != list(range(geo.drawables)):
            raise SystemExit("Blue V3 图层顺序无效，已停止。")
        background = Image.new("RGB", (960, 900), (169, 207, 236))
        pose = {k: v[2] for k, v in controls.items()}
        first = actor.paint(background, render_pose(pose, MESH_REVISION), 0.0)
        second = actor.paint(
            background,
            render_pose(
                {**pose, "EyeLOpen": 0.45, "EyeROpen": 0.45, "MouthOpenY": 0.45},
                MESH_REVISION,
            ),
            0.0,
        )
        if (
            ImageChops.difference(first, background).getbbox() is None
            or ImageChops.difference(first, second).getbbox() is None
        ):
            raise SystemExit("Blue V3 未渲染出两帧不同的表情，已停止。")
        print(
            f"Blue V3 ready · csmGet{render_order_api(geo.sdk)} · {geo.drawables} 个图层 · 两帧渲染通过",
            flush=True,
        )
    finally:
        actor.close()


# Build a verified temporary relay from the exact installed kit. Never edit the installed files.
RELAY_SHA = "@relay_sha@"
RELAY_PAYLOAD = "@relay_payload@"


def install_pacing(kit, folder):
    import base64
    import zlib

    data = json.loads(zlib.decompress(base64.b64decode(RELAY_PAYLOAD)))
    for name in (
        "studio.py",
        "obs_pipe.py",
        "obs_stress.py",
        "obs_check.py",
        "blue_worker.py",
        "program.py",
        "presenter.py",
        "stream_playout.py",
        "colab_voice.py",
        "show_policy.py",
        "stage_research.py",
        "showcase.py",
        "showboard.py",
        "directing.py",
        "stage_link.py",
        "stage_memory.py",
        "voice_host.py",
        "voice_expression.py",
        "drama_voice.py",
        "moss_voice.py",
        "record.py",
        "speech_wire.py",
        "rundown.py",
    ):
        (folder / name).write_text(data["modules"][name], encoding="utf-8")
    (folder / "push_route.py").write_text(PUSH_MODULE, encoding="utf-8")
    shutil.copytree(
        Path(__file__).with_name("web_scene"),
        folder / "web_scene",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    old = kit / "win-x64" / "Rehearsal.exe"
    exe = folder / "Rehearsal.exe"
    if data["chunks"] is None:
        # 公开构建没有底包，不能做差分，直接带上完整的音画模块
        shutil.copyfile(Path(__file__).with_name("Rehearsal.exe"), exe)
    else:
        patch_exe(old, exe, data["chunks"])
    with exe.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != RELAY_SHA:
            raise SystemExit("新版音画模块校验失败，已停止。")
    shutil.copyfile(old.with_name("WebRtcVad.dll"), folder / "WebRtcVad.dll")
    return exe


def patch_exe(old, exe, chunks):
    import base64

    with old.open("rb") as before, exe.open("xb") as after:
        if (
            hashlib.file_digest(before, "sha256").hexdigest()
            != "71b541654bd886950501f455178505c7ada049d03d3e0323ca50b0aa396d7261"
        ):
            raise SystemExit("原版音画模块不匹配，未修改安装目录。")
        for part, length in chunks:
            if type(part) is int:
                before.seek(part)
                if length != after.write(before.read(length)):
                    raise SystemExit("音画模块读取不完整。")
            else:
                after.write(base64.b64decode(part, validate=True))


def pacing_exe(kit):
    if os.getenv("XS_RELAY_DIR"):
        exe = Path(os.environ["XS_RELAY_DIR"]) / "Rehearsal.exe"
        with exe.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != RELAY_SHA:
                raise SystemExit("当前音画模块与启动器不一致。")
        return exe
    raise SystemExit("请从启动器运行音画检查。")


def private_stress(exe, root):
    from obs_stress import exercise

    if os.getenv("HER_AIR_ARMED") or os.getenv("HER_BILI_ROOM_FILE"):
        raise SystemExit("本地录制不能带开播授权。")
    stamp = root / "stress-passed.json"
    stamp.unlink(missing_ok=True)
    out = root / ("Stress-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    try:
        report = exercise(exe, out)
    except Exception as exc:  # noqa: BLE001 - report known local errors without leaking OBS details.
        print("未通过本地压测，未开播。", type(exc).__name__, flush=True)
        from obs_pipe import StreamStartError

        if isinstance(exc, StreamStartError):
            print(str(exc), flush=True)
        if type(exc) in (ValueError, RuntimeError, InterruptedError) and str(exc) in (
            "OBS audio interrupted",
            "OBS audio/video timing discrepancy",
            "OBS video pattern missing or frozen",
            "OBS test tone missing or clipped",
            "OBS test has unexpected audio",
            "short OBS test recording",
            "静音彩排检测到声音或缺少连续动作",
            "实际渲染速度不足",
            "录制文件中未检测到连续的 Blue 动作或测试语音",
            "未满足实时录制条件，请核对压测报告中的渲染、传输和布局数据",
            "已取消本地录制",
            "未加载新版音画模块",
            "录制的音画长度不足",
        ):
            print(str(exc), flush=True)
        raise SystemExit(1) from None
    if report.get("passed") is not True or report.get("public_broadcast") is not False:
        raise SystemExit("本地录制验证未通过。")
    if report.get("silent_fixture"):
        stamp = root / "silent-visual-passed.json"
        print("静音底包，只验证了画面，没有验证人声。", flush=True)
    stamp.write_text(
        json.dumps({"build": RELAY_SHA, "folder": out.name}), encoding="utf-8"
    )
    print(
        "压测输出帧数",
        report["frames"],
        "渲染最慢",
        report["peak_render_ms"],
        "ms，写入最慢",
        report["peak_write_ms"],
        "ms，最长连续补位",
        report["longest_gap"],
        "帧。",
        flush=True,
    )


def show_marker(root, retry=False):
    if os.getenv("XS_DESK") == "1":
        import re

        ticket = os.getenv("XS_ONE_SHOW", "")
        if not re.fullmatch(r"[a-f0-9]{32}", ticket):
            raise SystemExit("请从夜航控制台启动。")
        return root / (f"{ROOM}-" + ticket + ".used")
    first = root / f"{ROOM}-first-show.used"
    if not retry:
        return first
    # This manual retry belongs only to the interrupted Windows show. Never
    # erase/rename a previous authorization or re-arm on a network error.
    if (
        not first.is_file()
        or first.read_text(encoding="utf-8").strip() != "Live-20261228-041754"
    ):
        raise SystemExit(
            "未找到本机 041754 场次记录，未请求重试。请保留原来的 .used 文件。"
        )
    prior = root / f"{ROOM}-retry-20261228-041754.used"
    if (
        not prior.is_file()
        or prior.read_text(encoding="utf-8").strip() != "Live-20261228-051106"
    ):
        raise SystemExit(
            "未找到本机 051106 场次记录，未请求重试。请保留原来的 .used 文件。"
        )
    return root / f"{ROOM}-retry-20261228-051106.used"


def prepare(live, blue_only=False, stress=False, retry=False):
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Use Windows x64 and Python 3.12: py -3.12 launcher.py")
    script = str(Path(__file__).resolve())
    if live and show_marker(Path.home() / "XS-Voice-Local", retry).exists():
        raise SystemExit(
            "本场开播请求已使用，不会重复开播。请核对 OBS 和平台当前状态。"
        )
    root = unpack(Path.home())
    kit = root / "kit"
    os.chdir(kit)
    python = root / ".venv/Scripts/python.exe"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("HER_", "BILIBILIVE_", "PYTHON", "BLUE_"))
    }
    env.update(
        PYTHONUTF8="1",
        PYTHONPATH=os.pathsep.join(
            map(str, [kit / "renderer/stage", kit / "renderer", kit])
        ),
        HER_STAGE_PYTHON=str(python),
        PYGAME_HIDE_SUPPORT_PROMPT="1",
    )

    def py(*args, timeout=420):
        subprocess.run(
            [str(python), *args],
            env=env,
            check=True,
            timeout=timeout,
            stdin=sys.stdin if "--inside" in args else subprocess.DEVNULL,
        )

    pins = [*RENDER, WS_PACKAGE] + [
        line.strip()
        for line in Path("pk-requirements.txt").read_text().splitlines()
        if "==" in line
    ]
    check = "from importlib.metadata import version;import sys;sys.exit(int(not all(version(k)==v for k,v in (s.split('==') for s in sys.argv[1:]))))"
    status = subprocess.run(
        [str(python), "-c", check, *pins],
        check=False,
        env=env,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )
    if status.returncode:
        print("正在补齐直播依赖…", flush=True)
        py(
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--only-binary=:all:",
            "-q",
            *pins,
        )
    else:
        print("已复用本机直播环境。", flush=True)
    if not stress and os.getenv("HER_BILI_ROOM_FILE"):
        py(
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-q",
            "bilibili-api-python==17.4.2",
            "httpx",
        )
    if not shutil.which("ffmpeg", path=env["PATH"]):
        py(
            "-c",
            "import imageio_ffmpeg,shutil,sys; from pathlib import Path; shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(),Path(sys.executable).with_name('ffmpeg.exe'))",
        )
    env["PATH"] = str(python.parent) + os.pathsep + env["PATH"]
    library = locate()
    if library is None:
        raise SystemExit(
            "Set BLUE_CUBISM_CORE to the full path of an authorized Live2DCubismCore.dll (x64)."
        )
    env["BLUE_CUBISM_CORE"] = str(library)
    print("Checking Cubism Core:", library, flush=True)
    with tempfile.TemporaryDirectory(prefix="blue-core-", dir=root) as patch_dir:
        install_renderer(kit, Path(patch_dir))
        (Path(patch_dir) / "openblive_room.py").write_text(
            STUDIO_MODULE, encoding="utf-8"
        )
        if not blue_only:
            install_pacing(kit, Path(patch_dir))
            prepare_atlas(kit, root, Path(patch_dir), py)
            env["XS_RELAY_DIR"] = patch_dir
        env["PYTHONPATH"] = patch_dir + os.pathsep + env["PYTHONPATH"]
        if env.get("XS_HARBOR") != "1" or blue_only:
            py("-X", "utf8", "-u", script, "--inside", "--blue", timeout=70)
        else:
            print("夜航 · Blue V3 将通过 OBS 浏览器源进行本地检查。", flush=True)
        if blue_only:
            print("仅完成本机渲染自检，未开播。")
            return
        env.update(
            HER_ROOM=str(ROOM),
            HER_STAGE_LAYOUTS=str(kit / "obs-layouts.json"),
            HER_OBS_PORT=os.getenv("HER_OBS_PORT", ""),
            BLUE_SSH="ssh -T -o BatchMode=yes -o ConnectTimeout=12 my-ai-wife",
        )
        for name in ("HER_BILI_ROOM_FILE", "HER_OPENBLIVE_TOKEN", "HER_OBS_PASSWORD"):
            if os.getenv(name) and (not stress or name == "HER_OBS_PASSWORD"):
                env[name] = os.environ[name]
        if not stress and os.getenv("BLUE_STAGE_COLAB") == "1":
            # Only forward the trusted controller command, never its Google login.
            env["BLUE_STAGE_COLAB"] = "1"
            env["BLUE_COLAB_COMMAND"] = os.environ.get("BLUE_COLAB_COMMAND", "[]")
        elif not stress and os.getenv("BLUE_STAGE_DRAMA") == "1":
            env["BLUE_STAGE_DRAMA"] = "1"
        if live and os.getenv("BLUE_PUBLIC_RESEARCH") == "1":
            env["BLUE_PUBLIC_RESEARCH"] = "1"
        if live:
            env["HER_AIR_ARMED"] = "one-show"
        py(
            "-X",
            "utf8",
            "-u",
            script,
            "--inside",
            *(
                ["--stress"]
                if stress
                else ["--retry-live"]
                if retry
                else ["--live"]
                if live
                else []
            ),
            timeout=None,
        )


def authorized_room(folder):
    from bili_room import BiliRoom, RoomError

    path = os.getenv("HER_BILI_ROOM_FILE")
    if path:
        from bilibili_api import request_settings

        request_settings.set_wbi_retry_times(1)
        room = BiliRoom.from_file(path)
        if (room.room_id, room.uid) != (ROOM, OWNER):
            raise RoomError("本机配置与指定房间或主播不一致。")
        room._identity()
        info = room._read()
        if info["live_status"] != 0 or info.get("is_locked") or info.get("is_hidden"):
            raise RoomError("房间已在播或不可用。")
    else:
        from openblive_room import StudioRoom

        print("使用本机 OpenBlive Studio 核对主播和实时房间状态，无需再次扫码。")
        room = StudioRoom(ROOM, OWNER, AREAS)
        room.preflight()
        path = folder / "room.json"
        path.write_text(
            json.dumps(
                {
                    "room_id": ROOM,
                    "uid": OWNER,
                    "areas": AREAS,
                    "auth": "openblive-studio",
                }
            ),
            encoding="utf-8",
        )
    os.environ["HER_BILI_ROOM_FILE"] = str(Path(path).resolve())
    print("主播身份、房间及未开播状态已核对。")
    return room


class SingleAttempt:
    """One local permit. Consume immediately before the first platform start request."""

    def __init__(self, sdk, path, out):
        self.sdk, self.path, self.out = sdk, path, out
        self.used = False

    def claim(self):
        from bili_room import RoomError

        try:
            with self.path.open("x", encoding="utf-8") as f:
                f.write(self.out.name)
        except FileExistsError:
            raise RoomError("本次单场请求已使用，未重复开播。") from None
        self.used = True
        print(f"正在请求公开开播 {ROOM}，请保持 OBS、OpenBlive 和本窗口打开。")

    def call(self, action, **data):
        if action == "start":
            self.claim()
        return self.sdk.call(action, **data)


def show(room, exe, out, marker):
    import on_air

    if (
        os.getenv("HER_AIR_ARMED") != "one-show"
        or os.getenv("HER_ROOM") != str(ROOM)
        or (room.room_id, room.uid) != (ROOM, OWNER)
    ):
        raise SystemExit("场次授权或房间不符。")
    gate = SingleAttempt(getattr(room, "_sdk", None), marker, out)
    if gate.sdk is None:
        room.claim = gate.claim
    else:
        room._sdk = gate
    original = on_air.AirSession

    class LocalShow(original):
        @classmethod
        def local(cls, cancelled):
            if str(room.room_id) != os.environ.get("HER_ROOM"):
                raise ValueError("room mismatch")
            if gate.sdk is None:
                room.cancelled = cancelled
            return cls(room, cancelled)

        def verify(self):
            super().verify()
            print("OBS 已启动推流，正在持续核对本场。观众端播放需另行确认。")

        def close(self):
            super().close()
            if gate.used and not room._uncertain and room._session is None:
                print("房间已核实停播。")

    argv = sys.argv
    on_air.AirSession = LocalShow
    try:
        sys.argv = [
            str(Path(os.environ["XS_RELAY_DIR"]) / "studio.py")
            if os.getenv("XS_RELAY_DIR")
            else "renderer/stage/studio.py",
            "--supervised",
            "--model",
            "--autoplan",
            "--public-live",
            "--obs",
            str(exe),
            "--events",
            str(exe),
            "--seconds",
            "300",
            "--calls",
            "36",
            "--attention",
            "attention.json",
            "--out",
            str(out),
        ]
        print(
            "本机音画测试通过且小双决定开播后将公开推流。可用窗口里的收尾或急停按钮。"
        )
        runpy.run_path(sys.argv[0], run_name="__main__")
    finally:
        sys.argv = argv
        on_air.AirSession = original
        if not gate.used:
            print("本次未发送开播请求。")
        elif room._session is not None or room._uncertain:
            print(
                "尚未确认下播。请立即检查 OBS 和 B 站直播中心，必要时手动停止推流并下播。勿重复启动。"
            )
        print("本场本机目录", out)


def describe_failure(error, where):
    from obs_pipe import StreamStartError

    # A Windows file/pipe cleanup error must not hide a known startup error.
    seen = set()
    detail = ""
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, StreamStartError):
            return str(current) + detail
        if isinstance(current, PermissionError):
            tb = current.__traceback__
            if tb is not None:
                while tb.tb_next:
                    tb = tb.tb_next
                location = Path(tb.tb_frame.f_code.co_filename).name
                if location not in (
                    "studio.py",
                    "obs_pipe.py",
                    "stage_link.py",
                    "shutil.py",
                    "pathlib.py",
                    "blue_worker.py",
                    "tempfile.py",
                    "subprocess.py",
                    "launcher.py",
                ):
                    location = "本机模块"
                detail = f" Windows 权限错误（{location} 第 {tb.tb_lineno} 行，代码 {getattr(current, 'winerror', None) or current.errno}）。"
        current = current.__cause__ or current.__context__
    return f"{where} 未完成 ({type(error).__name__})。" + detail


def inside(live, stress=False, retry=False):
    from bili_room import RoomError
    from obs_check import verify
    from participants import check_events
    from stage_link import StageLink

    kit = Path.cwd()
    root = kit.parent
    exe = pacing_exe(kit)
    marker = show_marker(root, retry)
    if live and marker.exists():
        raise SystemExit(
            "本次单场开播请求已用过。请检查 OBS 和 B 站直播中心，不会重复开播。"
        )
    if not sys.stdin.isatty() and not (
        os.getenv("XS_DESK") == "1"
        and os.getenv("HER_OBS_PASSWORD")
        and (stress or os.getenv("HER_OPENBLIVE_TOKEN"))
    ):
        raise SystemExit("请在夜航控制台填写本机连接信息。")
    port, password = check_obs_connection()
    os.environ["HER_OBS_PORT"] = port
    os.environ["HER_OBS_PASSWORD"] = password
    if stress:
        subprocess.run(
            [str(exe), "init-layouts", os.environ["HER_STAGE_LAYOUTS"]],
            check=True,
            timeout=60,
        )
        return private_stress(exe, root)
    token = os.getenv("HER_OPENBLIVE_TOKEN") or getpass.getpass(
        "OpenBlive 外部 WS 鉴权 Token（输入不显示）> "
    )
    if not token.strip():
        raise SystemExit("缺少 OpenBlive 鉴权 Token。")
    os.environ["HER_OPENBLIVE_TOKEN"] = token
    where = f"OpenBLive 弹幕监听（127.0.0.1:12450，房间 {ROOM}）"
    try:
        print("检查", where)
        ensure_danmu(os.environ["HER_OPENBLIVE_TOKEN"])
        check_events(exe)
        where = "OBS（Show / Rehearsal / Xiaoshuang）"
        print("初始化七个布局，检查", where)
        sub = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("HER_")
            or k in ("HER_OBS_PASSWORD", "HER_OBS_PORT", "HER_STAGE_LAYOUTS")
        }
        subprocess.run(
            [str(exe), "init-layouts", sub["HER_STAGE_LAYOUTS"]],
            env=sub,
            check=True,
            timeout=60,
        )
        where = "SSH 主持与语音服务"
        link = StageLink()
        try:
            print("已连到小双主持服务", link.info["model"])
            if link.info.get("directed"):
                print("Drama 3 情绪语音已连接，跟随小双的表情和强度。")
        finally:
            link.close()
        out = root / (
            ("Live-" if live else "Check-") + datetime.now().strftime("%Y%m%d-%H%M%S")
        )
        if not live:
            where = "OBS 本机音画校准"
            out.mkdir()
            verify(exe, out / "obs-check.json")
        where = "主播登录和房间核对"
        with tempfile.TemporaryDirectory(dir=os.environ["LOCALAPPDATA"]) as tmp:
            room = authorized_room(Path(tmp))
            if live:
                where = "单场主持或输出"
                show(room, exe, out, marker)
            else:
                print("本机检查通过，未请求公开开播。")
    except BrokenPipeError:
        raise SystemExit("本机音画通道关闭，请查看上方编码、布局和补位记录。") from None
    except RoomError as e:
        raise SystemExit(str(e)) from None
    except Exception as e:  # noqa: BLE001 - Never print private SDK errors or endpoints.
        if str(e) in (
            "Blue 渲染器已尝试重启两次，仍未能稳定恢复，正在结束本场。",
            "OBS 播放时钟未恢复",
            "用户关闭了 Blue 窗口",
            "本场已取消",
            "Blue V3 初始化失败",
        ):
            raise SystemExit(str(e)) from None
        raise SystemExit(describe_failure(e, where)) from None


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--danmu",
        action="store_true",
        help="只检查本机弹幕监听，未启动时尝试开启，不开播",
    )
    mode.add_argument(
        "--blue", action="store_true", help="仅测试本机 Blue V3 渲染，不开播"
    )
    mode.add_argument(
        "--obs",
        action="store_true",
        help="只读检查本机 OBS 连接、密码和基础设置，不开播",
    )
    mode.add_argument(
        "--stress", action="store_true", help="Blue V3 本地录制压测，不连接直播间"
    )
    mode.add_argument(
        "--retry-live", action="store_true", help="仅手动重试中断的 051106 公开场次一次"
    )
    mode.add_argument(
        "--check-push", action="store_true", help="只检查推流域名解析，不申请开播"
    )
    mode.add_argument("--live", action="store_true", help="实际公开开播一次")
    ap.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    opt = ap.parse_args()
    if not (opt.check_push or opt.obs or opt.blue or opt.stress):
        require_identity()
    try:
        if opt.check_push:
            with tempfile.TemporaryDirectory() as tmp:
                script = Path(tmp) / "push_route.py"
                script.write_text(PUSH_MODULE, encoding="utf-8")
                module = runpy.run_path(str(script))
                try:
                    module["diagnose"]()
                except module["RouteError"] as error:
                    raise SystemExit(str(error)) from None
        elif opt.danmu or opt.obs:
            danmu_only(opt.inside, opt.obs)
        elif opt.blue:
            if opt.inside:
                blue_check()
            else:
                prepare(False, blue_only=True)
        else:
            (inside if opt.inside else prepare)(
                opt.live or opt.retry_live, stress=opt.stress, retry=opt.retry_live
            )
    except subprocess.CalledProcessError as e:
        raise SystemExit(e.returncode) from None
