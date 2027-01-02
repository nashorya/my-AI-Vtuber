"""Build a self-contained review page and a portable offline Blue rehearsal archive."""

import subprocess as sp
import zipfile
from html import escape as e
from pathlib import Path

from new_round import (
    MODEL,
    ORDER,
    ROOT,
    SECONDS,
    changed,
    checked,
    compile_plan,
    controls,
    encode,
    levels,
    observe,
    read,
    sha,
    stamp,
    topics,
)
from perform import FPS

DEST = Path("/workspace/shared/downloads")
SRC = Path(__file__).resolve().parent
STYLE = """*{box-sizing:border-box}body{margin:auto;padding:2rem 1rem 4rem;max-width:1020px;background:#eef3f8;color:#18334b;font:16px/1.7 system-ui,sans-serif}
main,section{background:white;border:1px solid #dbe7ef;border-radius:16px;padding:clamp(16px,3vw,32px);margin:.9rem auto}
h1,h2,h3{line-height:1.38;letter-spacing:.01em;margin:.6em 0 .4em}h1{font-size:clamp(24px,4vw,38px)}h2{font-size:1.3rem}h3{font-size:1.08rem}
a{color:#1959a2;text-underline-offset:4px}small,.muted{font-size:.9rem;color:#536b82}
b{color:#114c82}summary{cursor:pointer;padding:.5rem 0;font-weight:650}
details+details,article+article{border-top:1px solid #dee7ed;padding-top:.4rem;margin-top:.4rem}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr));gap:14px}
.tile{background:#eff7fb;border-radius:12px;padding:16px}p{margin:.6rem 0}
nav{display:flex;gap:.45rem;flex-wrap:wrap}nav a{background:#e7f0fc;border-radius:6px;padding:2px 9px;text-decoration:none}
figure{margin:0}video{width:100%;max-width:472px;max-height:70vh;background:#d8ebf6;border-radius:14px}
.ok{color:#146357}.draft{color:#a44c28}.tag{font-size:.85rem;letter-spacing:.15em;color:#37678a;font-weight:bold}
@media(min-width:720px){.watch{display:grid;grid-template-columns:minmax(280px,43%) auto;gap:24px}.watch figure{position:sticky;top:12px;align-self:start}}"""


def page(title, body):
    return f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{STYLE}</style><body>{body}</body></html>'


def moment(t):
    return f"{int(t) // 60:02}:{int(t) % 60:02}"


def ref_card(s):
    info = s["info"]
    note = s["notes"]
    offset = info["start"]
    url = f"https://www.bilibili.com/video/{s['id']}/?t={offset}"
    label = "本次选用" if s["new"] and s["use"] else "前次参考" if not s["new"] else "本次排除"
    use = s["use"] or "这段未纳入练习依据"
    proof = "".join(f"<li>{e(str(v))}</li>" for v in note["evidence"])
    return f"""<details><summary>{label} · {e(s["name"])}　<small>{e(use)}</small></summary>
    <p><a href="{url}" target="_blank" rel="noreferrer">{e(info["title"])}</a>　{moment(offset)}–{moment(offset + info["duration"])}</p>
    <small>片源发布者 {e(info["author"])}　·　以下为小双的观摩笔记</small>
    <p>{e(note["kind"])}</p><ol>{proof}</ol><p>{e(note.get("arc", note["peak"]))}</p>
    <p><b>想带进练习的经验</b>　{e(note["lesson"])}</p><p><b>不照搬的部分</b>　{e(note["avoid"])}</p></details>"""


def notes(curriculum):
    sources = curriculum["sources"]
    g = curriculum["guide"]
    n = sum(s["new"] for s in sources)
    m = sum(s["new"] and bool(s["use"]) for s in sources)
    name = {s["id"]: s["name"] for s in sources}
    lead = "".join(f"<p>{e(v)}</p>" for v in g["contrasts"])
    scale = "".join(
        f'<div class="tile"><b>{k} 档</b><br>{e(g["scale"][str(k)])}</div>' for k in levels
    )
    groups = "".join(
        f"<p><b>{e('、'.join(t[1] for t in topics[6 * i : 6 * i + 6]))}　·　{e(name[r['id']])}</b><br>{e(r['note'])}</p>"
        for i, r in enumerate([g["groups"][str(k)] for k in range(1, 7)])
    )
    refs = "".join(ref_card(s) for s in sources)
    return page(
        "小双的观摩笔记",
        f"""<main><div class="tag">BLUE　/　01　观摩</div><h1>同样是笑，什么时候松一口气？</h1>
    <p>小双用 AGY Helium Low 看完 {n} 段新的无声视频，选用 {m} 段，另参考之前的 3 段。下文保留了她的判断和推测。强度是她对画面的主观感受。无声片段无法确定当事人的真实心情。</p>
    <small>笔记时间从每段开头算起。展开下方片源可以跳转到 B 站对应位置。视频未收录在笔记中。</small></main>
    <section><h2>她看到的差别</h2>{lead}</section>
    <section><h2>给 Blue 的四档分寸</h2><div class="cols">{scale}</div><p>{e(g["eyes"])}</p><p>{e(g["mouth"])}</p><p>{e(g["recovery"])}</p></section>
    <section><h2>她给自己挑的练习</h2>{groups}</section><section><h2>片源与逐段观察</h2>{refs}</section>""",
    )


if __name__ == "__main__" and __import__("sys").argv[1:] == ["notes"]:
    (DEST / "Blue-Observe.html").write_text(notes(read(ROOT / "curriculum.json")))


def verify(r, book):
    folder = Path(r["folder"])
    for field in ("actor", "review"):
        candidates = [read(f) for f in folder.glob(field + "*.json") if read(f)["job"] == r[field]]
        assert len(candidates) == 1
        response = candidates[0]
        assert response["model"] == MODEL
        if field == "actor":
            assert response["at"] >= book["at"] and response["answer"] == r["plans"]
            source = next(s for s in book["sources"] if s["id"] == r["source"] and s["use"])
            assert response["reference_sha256"] == source["info"]["sha256"]
            number = int(folder.name.split("-")[-1])
            prev = Path("everyday/7") if not number else ROOT / f"{r['idx']:02}-{number - 1}"
            assert response["mp4_sha256"] == sha((prev / "full.mp4").read_bytes())
        else:
            assert response["at"] >= book["at"] and response["answer"] == r["verdict"]
            movie = folder / "full.mp4"
            assert response["mp4_sha256"] == r["sha256"] == sha(movie.read_bytes())
            if r.get("slow"):
                from perform import stream_hash

                slow = folder / "slow.mp4"
                assert sha(slow.read_bytes()) == response["slow_sha256"] == r["slow"]
                assert stream_hash(movie) == stream_hash(slow)
            count = sp.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=nb_frames",
                    "-of",
                    "csv=p=0",
                    str(movie),
                ]
            )
            assert int(count) == r["seconds"] * FPS * len(r["targets"])
    assert r["guide"] == book["job"]
    assert r["source"] == book["guide"]["groups"][str(1 + (r["idx"] - 1) // 6)]["id"]
    checked(r["verdict"], r["targets"])
    compile_plan(r["plans"], r["targets"], True, r["seconds"])
    for k, v in r["plans"].items():
        assert changed({k: v}) == r["extensions"][k]


def catalog(rows):
    accepted = {}
    pending = {}
    for r in rows:
        for pos, level in enumerate(r["targets"]):
            k = str(level)
            code = f"{r['idx']:02}-{k}"
            assert code not in accepted
            result = dict(
                intensity=level,
                emotion=r["emotion"],
                scene=r["scene"],
                plan=r["plans"][k],
                extensions=r["extensions"][k],
                hold=True,
                duration_ms=1000 * r.get("seconds", SECONDS),
                framing=r["framing"],
                mesh_revision=r["mesh_revision"],
                video=r["folder"] + "/full.mp4",
                offset_ms=pos * 1000 * r.get("seconds", SECONDS),
                verdict=r["verdict"][k],
                source=r["source"],
                review=r["review"],
                actor=r["actor"],
            )
            if result["verdict"]["satisfied"]:
                accepted[code] = result
                pending.pop(code, None)
            else:
                pending[code] = result
    return accepted, pending


def field_notes(answer):
    body = "<section><h2>小双写给自己的复盘</h2>"
    for k, heading in [
        ("takeaway", "这轮最想记住的"),
        ("eyes", "眼睛"),
        ("mouth", "嘴型"),
        ("timing", "节奏"),
    ]:
        body += f"<p><b>{heading}</b>　{e(answer[k])}</p>"
    for i in range(6):
        body += f"<h3>{e(topics[i * 6][0])}</h3><p>{e(answer['groups'][str(i + 1)])}</p>"
    return body + "<h3>下一步</h3><p>" + e(answer["next"]) + "</p></section>"


def directory(rows, book, accepted, pending, recap=None):
    n = len(accepted)
    total = n + len(pending)
    source_names = {s["id"]: s["name"] for s in book["sources"]}
    nav = "".join(
        f'<a href="#s{i}">{e(topics[i - 1][1])}</a>'
        for i in range(1, 37)
        if any(r["idx"] == i for r in rows)
    )
    open_list = "、".join(f"{r['emotion']} {r['intensity']}" for r in pending.values()) or "无"
    body = f"""<main><div class="tag">BLUE　/　02　表情练习</div><h1>小双的表情练习室</h1>
    <p>小双以 AGY Helium Low 控制自然待机 V2，写关键帧后观看完整录像。分档练习每档 5 秒，独立情境表演由她自己决定时长。录像原速无声。她回看了 {total} 档，其中 {n} 档自己满意。重练前的判断也保留在下面。</p>
    <p><a href="notes.html">查看她的观摩笔记与 B 站片源</a>　·　<a href="accepted-params.json">已选参数</a></p>
    <small>标为“扩展”的参数需独立渲染器。读感是小双自己的估计。段与段之间会切回起始姿势。</small>
    <p class="draft">仍需调整　{open_list}</p><nav>{nav}</nav></main>"""
    picks = []
    for idx in range(1, 37):
        choices = [a for a in accepted.values() if a["emotion"] == topics[idx - 1][1]]
        if not choices:
            continue
        a = min(choices, key=lambda a: abs(a["intensity"] - a["verdict"]["perceived"]))
        offset = a["offset_ms"] // 1000
        url = a["video"] + "#t=" + str(offset) + "," + str(offset + a["duration_ms"] // 1000)
        picks.append(f'<a href="{url}">{e(a["emotion"])} · {a["intensity"]} 档</a>')
    body += (
        "<section><h2>她愿意保留的练习</h2><p>每种有入选片段的情绪选一段，从对应时间起播。部分播放器会从头播放。</p><nav>"
        + "".join(picks)
        + "</nav></section>"
    )
    if recap:
        body += field_notes(recap["answer"])
    for idx in ORDER:
        matches = [r for r in rows if r["idx"] == idx]
        if not matches:
            continue
        r = matches[0]
        body += f"""<section id="s{idx}"><div class="tag">{idx:02}　/　{e(topics[idx - 1][0])}</div>
        <h2>{e(r["emotion"])}　<small>{e(r["scene"])}</small></h2>
        <p class="muted">参考 {e(source_names[r["source"]])}　·　{e(book["guide"]["groups"][str(1 + (idx - 1) // 6)]["note"])}</p>"""
        for no, r in enumerate(matches):
            label = "初练" if not no else "重练 " + str(no)
            if r.get("seconds", SECONDS) != SECONDS:
                label = "情境练习 · " + str(r["seconds"]) + " 秒"
                body += "<p>" + e(r["scene"]) + "</p>"
            url = r["folder"] + "/full.mp4"
            body += f"""<div class="watch"><figure><h3>{label}　<small>{" / ".join(str(k) for k in r["targets"])} 档</small></h3><video preload="none" playsinline controls src="{url}"></video><br><a href="{url}">打开这段原片</a></figure><div>"""
            for pos, k in enumerate(map(str, r["targets"])):
                v = r["verdict"][k]
                status = (
                    '<b class="ok">她满意</b>'
                    if v["satisfied"]
                    else '<b class="draft">这版不满意</b>'
                )
                ex = "扩展　" + ", ".join(r["extensions"][k]) if r["extensions"][k] else "无扩展形变"
                body += f"""<article><h3>{k} 档　{status}　<small>{moment(pos * r.get("seconds", SECONDS))} 起 · 读感 {v["perceived"]}</small></h3>
                <p>{e(v["feeling"])}</p><p>{e(v["lesson"])}</p>
                <details><summary>意图、眼口和动作依据</summary><p>{e(r["plans"][k]["intent"])}</p><p>{e(v["evidence"])}</p>
                <p>{e(v.get("face", ""))}</p><small>{e(ex)}</small></details></article>"""
            body += "</div></div>"
        body += '<a href="#">回到目录 ↑</a></section>'
    return page("小双的表情练习室", body)


def publish(full=True):
    book = read(ROOT / "curriculum.json")
    assert book["guide"] == read(ROOT / "reflection.json")["answer"]
    assert book["sources"] == [observe(s) for s in read(ROOT / "selection.json")]
    rows = [read(p) for p in sorted(ROOT.glob("??-*/experience.json"))]
    for r in rows:
        verify(r, book)
    accepted, pending = catalog(rows)
    if full:
        assert set(accepted) | set(pending) == {f"{idx:02}-{k}" for idx in ORDER for k in levels}
    meta = dict(
        model=MODEL,
        compiled=stamp(),
        watched=sum(s["new"] for s in book["sources"]),
        used=sum(s["new"] and bool(s["use"]) for s in book["sources"]),
        baseline=sha(Path("everyday/7/full.mp4").read_bytes()),
        takes=len(rows),
        reviewed=sum(len(r["targets"]) for r in rows),
        accepted=len(accepted),
        pending=len(pending),
    )
    recap = None
    if full:
        recap = read(ROOT / "recap.json")
        assert recap["reviews"] == [r["review"] for r in rows]
        assert (recap["accepted"], recap["pending"]) == (len(accepted), len(pending))
        (DEST / "Blue-Recap.html").write_text(page("小双的练习复盘", field_notes(recap["answer"])))
    course_notes = notes(book)
    (DEST / "Blue-Observe.html").write_text(course_notes)
    archive = DEST / "Blue-Study.zip" if full else ROOT / "trial.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", directory(rows, book, accepted, pending, recap))
        if recap:
            z.writestr("recap.json", encode(recap))
        z.writestr("notes.html", course_notes)
        z.writestr("summary.json", encode(meta))
        z.writestr("observations.json", encode(book))
        z.writestr("journal.json", encode(rows))
        z.writestr("accepted-params.json", encode(accepted))
        z.writestr("pending.json", encode(pending))
        z.writestr(
            "extensions-only.json", encode({k: v for k, v in accepted.items() if v["extensions"]})
        )
        z.writestr("controls.json", encode(controls))
        z.writestr(
            "REPLAY.md",
            (SRC / "REPLAY.md")
            .read_text()
            .split("单独的复测包")[0]
            .replace("例如生气 80 档", "请先在 accepted-params.json 中选择可用的档位")
            .replace("30-80", next(iter(accepted), "01-20")),
        )
        for fn in ("blue36.json", "blue_mesh.py", "replay.py", "study.py", "perform.py"):
            z.write(SRC / fn, "renderer/" + fn)
        for row in rows:
            part = row["folder"] + "/full.mp4"
            z.write(part, part, compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for r in rows:
            assert sha(z.read(r["folder"] + "/full.mp4")) == r["sha256"]
    print(meta, archive, archive.stat().st_size, sha(archive.read_bytes()))


if __name__ == "__main__" and __import__("sys").argv[1:] == ["publish"]:
    publish()
