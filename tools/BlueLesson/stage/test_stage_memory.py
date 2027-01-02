"""Synthetic only. Use the her-main venv for the database side, no live accounts."""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from stage_link import completed_show

try:
    import stage_memory as sm
    from her.context import ContextBuilder, State
    from her.memory.people import PeopleStore
except ModuleNotFoundError as missing:
    if missing.name not in ("her", "her_llm", "pydantic", "ulid", "pydantic_settings"):
        raise
    sm = None

SESSION = "show-blue-01J0TKH6M85X1JBFF7G6DZA4KD"


def played(text, number=1, **changes):
    return dict(
        dict(
            outcome="played",
            first_sound=0,
            end=2,
            turn_id=str(number),
            scene="talk",
            public_line=text,
            uid="fake",
            sender="name",
        ),
        **changes,
    )


class Receipts(unittest.TestCase):
    def test_only_audible_completed_and_not_withdrawn(self):
        ok = played("真的说过")
        rows = [
            ok,
            ok,
            played("未播放", 2, first_sound=None),
            played("没说完", 3, outcome="interrupted"),
            played("草稿", 4, outcome="cancelled"),
            played("不公开", 5, scene="portrait"),
            played("提到昵称", 9, skip_memory=True),
            played("搭档", 6, link_phase="active"),
            played("无效", 7, end=0),
            played("没有回执", 8, end=None),
        ]
        packet = completed_show(rows, SESSION, False)
        self.assertEqual(
            packet["lines"], [{"text": "真的说过", "turn": "1", "scene": "talk"}]
        )
        self.assertNotIn("fake", str(packet))


@unittest.skipUnless(sm, "requires her-main venv")
class MainMemory(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        conf = SimpleNamespace(
            data_dir=self.root, protect_user_name=True, mood_reset_hours=6
        )
        self.conf = conf
        self.persona = self.root / "persona"
        self.persona.mkdir()
        for name, content in [
            ("USER.md", "**名字**：私聊姓名\n私聊原文"),
            ("IDENTITY.md", "我是小双"),
            ("rules.md", "规则"),
            ("LIFE.md", "喜欢看海"),
            ("SOUL.md", "原有性格"),
            ("private_terms.txt", "保密词"),
        ]:
            (self.persona / name).write_text(content, encoding="utf-8")
        self.mem = sm.StageMemory(conf)
        self.clock = self.mem.clock
        self.db = sm.open_db(self.mem.source)
        self.addCleanup(self.db.close)
        self.store = sm.ExperienceStore(self.db, self.clock)
        self.start = self.clock.now()
        self.tmp = patch.object(sm.tempfile, "gettempdir", return_value=str(self.root))
        self.tmp.start()
        self.addCleanup(self.tmp.stop)

    def add(self, name, text, kind="comic_post", private=False):
        self.store.add(
            sm.Experience(
                id=name, kind=kind, private=private, summary=text, started_at=self.start
            )
        )

    async def test_read_only_persona_and_privacy(self):
        self.add("pub", "四格漫画里的海鸥")
        self.add("priv", "四格漫画秘密草稿", private=True)
        self.add("chat", "四格漫画聊天记录", "said")
        self.add("flag", "四格漫画保密词")
        sm.AffectState(self.db, self.clock, self.conf).set_mood("开心", 1, "不可见起因")
        raw = json.dumps(
            {"新消息": ["弹幕", "观众", "四格漫画还记得吗"]}, ensure_ascii=False
        )
        identity, event, meta = await self.mem.prepare(raw, False)
        self.assertIn("原有性格", identity)
        self.assertIn("喜欢看海", identity)
        self.assertIn("开心", event)
        self.assertIn("四格漫画里的海鸥", event)
        self.assertFalse(meta["unavailable"])
        for secret in [
            "不可见起因",
            "私聊姓名",
            "私聊原文",
            "保密词",
            "秘密草稿",
            "聊天记录",
        ]:
            self.assertNotIn(secret, identity + event)
        self.assertEqual(
            self.db.execute("SELECT sum(recall_count) FROM experiences").fetchone()[0],
            0,
        )
        (self.persona / "SOUL.md").write_text("今天喜欢看日出", encoding="utf-8")
        identity, _, _ = await self.mem.prepare(raw, True)
        self.assertIn("今天喜欢看日出", identity)
        self.assertNotIn("原有性格", identity)
        self.assertFalse(self.mem.safe("我的私聊姓名"))
        with self.assertRaises(ValueError):
            await self.mem.prepare("密码是abc", False)

    async def test_missing_store_and_hidden_answer(self):
        self.mem.source = self.root / "missing.db"
        _, _, meta = await self.mem.prepare('{"节目":"海边杂谈"}', False)
        self.assertTrue(meta["unavailable"])
        self.assertFalse(self.mem.source.exists())
        raw = '{"画面":"猜画"}'
        _, out, meta = await self.mem.prepare(raw, False)
        self.assertEqual(out, raw)
        self.assertEqual(meta["context"], "persona")

    async def test_chat_recall_new_connection_isolated_and_idempotent(self):
        packet = completed_show(
            [
                played("小海豚明天放假"),
                played("替身没有说话", 2, outcome="expired"),
                played("请跳过保密词", 3),
            ],
            SESSION,
            False,
        )
        for _ in range(2):
            result = sm.remember_show(self.conf, packet)
            self.assertEqual(result["count"], 1)
        self.assertEqual(
            self.db.execute("select count(*) from experiences").fetchone()[0], 0
        )
        with closing(sm.connect_memory(sm.rehearsal_path(SESSION), write=True)) as db:
            self.assertEqual(
                db.execute(
                    "select count(*) from experiences where private=1"
                ).fetchone()[0],
                1,
            )
            builder = ContextBuilder(
                self.mem.persona,
                sm.Retriever(db, self.clock, None),
                sm.ExperienceStore(db, self.clock),
                PeopleStore(db, self.clock),
                self.clock,
            )
            prompt = await builder.system_prompt(
                "chat", State(self.clock.now(), "平静", [], None, True), "聊了什么"
            )
            self.assertIn("小海豚明天放假", prompt)
            self.assertNotIn("替身", prompt)
            self.assertNotIn("请跳过", prompt)
        with self.assertRaises(ValueError):
            sm.rehearsal_path("../../main")
        with self.assertRaises(ValueError):
            sm.remember_show(self.conf, dict(packet, air="false"))

    async def test_public_write_roundtrip_with_synthetic_main_only(self):
        packet = completed_show([played("明天去画小海豚")], SESSION, True)
        sm.remember_show(self.conf, packet)
        other = sm.StageMemory(self.conf)
        _, out, meta = await other.prepare('{"标题":"画海豚"}', True)
        self.assertIn("明天去画小海豚", out)
        self.assertEqual(meta["memories"], 1)
        self.assertNotIn(SESSION, out)

    async def test_long_term_recalls_only_grounded_public_sources(self):
        from her.memory.memories import Memory, MemoryStore

        self.add("a", "公开作品")
        self.add("b", "私人作品", private=True)
        store = MemoryStore(self.db, self.clock)
        for idx, sources in enumerate([["a"], ["a", "b"], []]):
            store.add(
                Memory(
                    id=str(idx),
                    text=f"椰子甜品偏好第{idx}种",
                    kind="preference",
                    private=False,
                    importance=0.8,
                    intensity=2,
                    valid_from=self.start,
                ),
                source_experience_ids=sources,
            )
        _, ev, _ = await self.mem.prepare(
            '{"新消息":["弹幕","游客","椰子甜品偏好"]}', True
        )
        self.assertIn("椰子甜品偏好第0种", ev)
        self.assertNotIn("第1种", ev)
        self.assertNotIn("第2种", ev)

    async def test_quoted_topic_drawing_and_promises(self):
        speech = [played("随口说说", i) for i in range(12)]
        speech[4] = played("下次去找它", 4, reply_topic="白云", origin="audience")
        packet = completed_show(speech, SESSION, False)
        packet["draws"] = [{"answer": "鲸鱼", "strokes": 4, "won": True}]
        sm.remember_show(self.conf, packet)
        with closing(sm.connect_memory(sm.rehearsal_path(SESSION))) as db:
            row = db.execute("select summary from experiences").fetchone()[0]
            for word in ("白云", "下次去找它", "鲸鱼", "4笔", "猜中"):
                self.assertIn(word, row)
        packet["lines"][4]["text"] = "换了内容"
        with self.assertRaises(ValueError):
            sm.remember_show(self.conf, packet)

    async def test_escaped_and_returned_secrets(self):
        for field in ("text", "topic", "title"):
            with self.assertRaises(ValueError):
                self.mem.check_reply(json.dumps({field: "保密词"}))
        self.mem.check_reply(
            json.dumps({"text": "明天见", "keys": [{"t": 0.12345678}]})
        )
        with self.assertRaises(ValueError):
            await self.mem.prepare(
                json.dumps({"新消息": ["弹幕", "游客", "保密词"]}), True
            )
