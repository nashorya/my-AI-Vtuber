"""Run with Python 3.12 in harbor_app. No account or OBS required."""

import ast
import builtins
import dis
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import desk
import launcher


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.settings = {
            "password": "OBS-fixture",
            "token": "Studio-fixture",
            "port": "",
            "core": "",
            "classic": False,
        }

    def test_colab_does_not_start_with_local_checks_or_fall_back_to_fish(self):
        with patch.dict(
            os.environ, BLUE_STAGE_COLAB="1", BLUE_COLAB_COMMAND='["fixture"]'
        ):
            for mode in ("check", "stress", "live"):
                _, env = desk.options(mode, {**self.settings, "drama": True})
                self.assertEqual("BLUE_STAGE_COLAB" in env, mode == "live")
                self.assertEqual("BLUE_COLAB_COMMAND" in env, mode == "live")
                if mode == "live":
                    self.assertNotIn("BLUE_STAGE_DRAMA", env)

    def test_no_ambient_authority(self):
        with patch.dict(
            os.environ,
            HER_AIR_ARMED="one-show",
            HER_BILI_ROOM_FILE="old",
            XS_HARBOR_URL="other",
        ):
            for mode in ("check", "live", "stress"):
                cmd, env = desk.options(mode, self.settings)
                self.assertEqual("--live" in cmd, mode == "live")
                self.assertEqual("HER_OPENBLIVE_TOKEN" in env, mode != "stress")
                self.assertNotIn("HER_AIR_ARMED", env)
                self.assertNotIn("HER_BILI_ROOM_FILE", env)
                self.assertNotIn("XS_HARBOR_URL", env)
                self.assertEqual(env["XS_HARBOR"], "1")
                self.assertEqual(env["XS_STAGE_SKIN"], "pixel")
                for key in ("password", "token"):
                    self.assertNotIn(self.settings[key], str(cmd))
                    self.assertNotIn(
                        self.settings[key],
                        desk.safe_line("value " + self.settings[key], self.settings),
                    )

    def test_no_implicit_platform_identity(self):
        for value in ("", "0", "-5", "01", "１２", "7/8", str(2**64)):
            with patch.dict(os.environ, STAGE_BILI_ROOM_ID=value):
                self.assertIsNone(launcher._account_number("STAGE_BILI_ROOM_ID"))
        with patch.dict(os.environ, STAGE_BILI_ROOM_ID="42", STAGE_BILI_OWNER_UID="84"):
            _, env = desk.options("live", self.settings)
            self.assertEqual(env["STAGE_BILI_ROOM_ID"], "42")
            self.assertEqual(env["STAGE_BILI_OWNER_UID"], "84")
            self.assertEqual(launcher._account_number("STAGE_BILI_ROOM_ID"), 42)
        for room, owner in ((None, 84), (42, None), (None, None)):
            with patch.object(launcher, "ROOM", room), patch.object(launcher, "OWNER", owner):
                with self.assertRaises(SystemExit):
                    launcher.require_identity()

    def test_single_show(self):
        with TemporaryDirectory() as tmp:
            _, env = desk.options("live", self.settings)
            with patch.dict(os.environ, env):
                marker = launcher.show_marker(Path(tmp))
                marker.touch()
                self.assertTrue(launcher.show_marker(Path(tmp)).exists())
            _, env = desk.options("live", self.settings)
            with patch.dict(os.environ, env):
                other = launcher.show_marker(Path(tmp))
                self.assertNotEqual(marker, other)
                self.assertTrue(marker.exists())

    def test_private_without_token_and_legacy(self):
        self.settings.update(token="", classic=True)
        flags, env = desk.options("stress", self.settings)
        self.assertIn("--stress", flags)
        self.assertEqual(env["XS_HARBOR"], "0")
        with self.assertRaises(ValueError):
            desk.options("live", self.settings)

    def test_skin_choice(self):
        for skin, harbor, name in (("pixel", "1", "pixel"), ("night", "1", "night"), ("classic", "0", "pixel")):
            fields = {**self.settings, "skin": skin, "classic": skin == "classic"}
            with patch.dict(os.environ, XS_STAGE_SKIN="other"):
                _, env = desk.options("stress", fields)
            self.assertEqual((env["XS_HARBOR"], env["XS_STAGE_SKIN"]), (harbor, name))

    def test_no_undefined_names(self):
        # 界面代码只有打开窗口才会执行，名字写错要在这里就拦住
        known = set(vars(desk)) | set(dir(builtins)) | {"root"}

        def walk(code):
            for step in dis.get_instructions(code):
                if step.opname in ("LOAD_GLOBAL", "LOAD_NAME"):
                    self.assertIn(step.argval, known, code.co_name)
            for inner in code.co_consts:
                if hasattr(inner, "co_code") and inner.co_name not in classes:
                    walk(inner)
                elif hasattr(inner, "co_code"):
                    for method in inner.co_consts:
                        if hasattr(method, "co_code"):
                            walk(method)

        source = Path(desk.__file__).read_text("utf8")
        classes = {n.name for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef)}
        walk(compile(source, "desk.py", "exec"))

    def test_every_character_has_a_pixel_glyph(self):
        drawn = json.loads((desk.ART / "ink.json").read_text("utf8"))["chars"]
        text = Path(desk.__file__).read_text("utf8")
        missing = {c for c in text if c.isprintable()} - set(drawn)
        self.assertFalse(missing, "改了界面文字后请重新运行 make_console.py")

    def test_no_plaintext_storage(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(desk, "DATA", Path(tmp)),
            patch.object(desk, "CONFIG", Path(tmp) / "test.dat"),
        ):
            with (
                patch.object(desk, "protect", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                desk.save(self.settings)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_dpapi(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(desk, "DATA", Path(tmp)),
            patch.object(desk, "CONFIG", Path(tmp) / "test.dat"),
        ):
            desk.save(self.settings)
            self.assertNotIn(b"OBS-fixture", desk.CONFIG.read_bytes())
            self.assertEqual(self.settings, desk.load())

    def test_drama_opt_in_only(self):
        with patch.dict(
            os.environ, BLUE_STAGE_DRAMA="1", FISH_API_KEY="test", MOSS_API_KEY="test"
        ):
            for flag in (None, False, "false", True):
                for mode in ("stress", "check", "live"):
                    _, env = desk.options(mode, {**self.settings, "drama": flag})
                    self.assertEqual(
                        env.get("BLUE_STAGE_DRAMA"),
                        "1" if flag is True and mode != "stress" else None,
                    )
                    self.assertNotIn("FISH_API_KEY", env)
                    self.assertNotIn("MOSS_API_KEY", env)
