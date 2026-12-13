"""Lock-screen imports and playback. Fixtures and settings stay inside the test directory."""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
APP = runpy.run_path(str(ROOT / "app/02os-appearance"))
EXT = ROOT / "base/extensions/02-lock-screen@02os"


def generate(output, *args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    *args, str(output)], check=True, timeout=30)


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration",
        "-of", "json", str(path),
    ]))


class Settings:
    def __init__(self):
        self.media = ""
        self.writable = True

    def get_string(self, key):
        assert key == "media"
        return self.media

    def set_string(self, key, value):
        assert key == "media"
        if self.writable:
            self.media = value
        return self.writable


class LockMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.fixtures = Path(tmp.name)
        cls.image = cls.fixtures / "photo with ' quotes.jpg"
        cls.clip = cls.fixtures / "clip.mp4"
        cls.long_clip = cls.fixtures / "long.mp4"
        cls.short_clip = cls.fixtures / "short.webm"
        cls.login_clip = cls.fixtures / "login-test.webm"
        cls.over_limit = cls.fixtures / "over-20.webm"
        generate(cls.image, "color=size=120x160:color=blue", "-frames:v", "1")
        generate(cls.clip, "testsrc2=size=160x90:rate=5:duration=20",
                 "-f", "lavfi", "-i", "sine=duration=20", "-c:v", "mpeg4", "-c:a", "aac")
        generate(cls.long_clip, "testsrc2=size=160x90:rate=5:duration=20.2", "-c:v", "mpeg4")
        generate(cls.short_clip, "testsrc2=size=160x90:rate=24:duration=0.5", "-c:v", "libvpx")
        generate(cls.login_clip, "testsrc2=size=256x144:rate=24:duration=18.25",
                 "-an", "-c:v", "libvpx", "-pix_fmt", "yuv420p")
        generate(cls.over_limit, "color=size=32x32:rate=5:duration=20.2", "-c:v", "libvpx")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.root = self.work / "02os/lock-screen"
        self.settings = Settings()

    def prepare(self, source, kind):
        return APP["prepare_lock_media"](source, kind, self.root)

    def save(self, name):
        return APP["save_lock_media"](self.settings, self.root, name)

    def test_image_private_copy_and_restore_black(self):
        original = self.image.read_bytes()
        name = self.prepare(self.image, "image")
        self.assertTrue(self.save(name))
        self.assertRegex(name, r"^[0-9a-f]{32}\.png$")
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / name).stat().st_mode & 0o777, 0o600)
        self.assertEqual(probe(self.root / name)["streams"][0]["codec_name"], "png")
        self.assertTrue(self.save(""))
        self.assertEqual(self.settings.media, "")
        self.assertFalse((self.root / name).exists())
        self.assertEqual(self.image.read_bytes(), original)

    def test_full_size_jpeg_for_both_screens(self):
        # Larger JPEGs can probe as image2 instead of jpeg_pipe. Import only
        # the selected file, including when its name resembles a sequence.
        helper = runpy.run_path(str(ROOT / "app/02os-login-media-helper"))
        source = self.work / "wallpaper-01.jpeg"
        generate(source, "testsrc2=size=1920x1080", "-frames:v", "1")
        normalized = self.root / self.prepare(source, "image")
        self.assertEqual(probe(normalized)["streams"], [
            {"codec_name": "png", "width": 1920, "height": 1080},
        ])
        published = helper["set_login_media"](normalized, self.work / "login", expected_uid=os.getuid())
        self.assertTrue(published["ok"])
        damaged = self.work / "damaged.jpg"
        damaged.write_bytes(b"\xff\xd8\xffinvalid")
        with self.assertRaises(ValueError):
            self.prepare(damaged, "image")

    def test_exact_limit_strips_audio_and_replaces_image(self):
        image = self.prepare(self.image, "image")
        self.assertTrue(self.save(image))
        clip = self.prepare(self.clip, "video")
        self.assertTrue(self.save(clip))
        self.assertFalse((self.root / image).exists())
        self.assertRegex(clip, r"^[0-9a-f]{32}\.webm$")
        media = probe(self.root / clip)
        self.assertEqual(float(media["format"]["duration"]), 20)
        self.assertEqual(media["streams"], [{"codec_name": "vp8", "width": 160, "height": 90}])
        self.assertEqual(len(probe(self.clip)["streams"]), 2)

    def test_bad_duration_format_or_data_keeps_previous_selection(self):
        name = self.prepare(self.image, "image")
        self.assertTrue(self.save(name))
        with self.assertRaisesRegex(ValueError, "20 seconds"):
            self.prepare(self.long_clip, "video")
        damaged = self.work / "damaged.webm"
        damaged.write_bytes(b"invalid")
        audio = self.work / "audio.mp4"
        generate(audio, "sine=duration=1", "-c:a", "aac")
        for path, kind in ((damaged, "video"), (audio, "video"), (self.clip, "image"),
                           (self.image, "video"), (self.work, "image"), (self.clip, "desktop")):
            with self.subTest(path=path, kind=kind), self.assertRaises(ValueError):
                self.prepare(path, kind)
        self.assertEqual(self.settings.media, name)
        self.assertEqual(list(self.root.iterdir()), [self.root / name])

    def test_read_only_setting_and_paths_outside_managed_media(self):
        previous = self.prepare(self.image, "image")
        self.assertTrue(self.save(previous))
        self.settings.writable = False
        new = self.prepare(self.short_clip, "video")
        self.assertFalse(self.save(new))
        self.assertFalse((self.root / new).exists())
        self.assertEqual(self.settings.media, previous)
        self.assertTrue((self.root / previous).exists())
        link = self.root / ("e" * 32 + ".png")
        link.symlink_to(self.image)
        self.settings.writable = True
        for value in (link.name, str(self.image), "../photo.png", "anything.mp4"):
            self.assertFalse(self.save(value))
            self.settings.media = value
            self.assertTrue(self.save(""))
        self.assertTrue(self.image.exists())
        self.assertTrue(link.is_symlink())

    @unittest.skipUnless(shutil.which("gjs"), "requires GJS")
    def test_decoder_loops_then_stops_and_rejects_invalid_content(self):
        clip = self.root / self.prepare(self.short_clip, "video")
        invalid = self.work / "invalid.webm"
        invalid.write_bytes(b"not a clip")
        too_long = self.work / "too-long.webm"
        generate(too_long, "color=size=32x32:rate=1:duration=21", "-c:v", "libvpx")
        subprocess.run(["gjs", "-m", str(TESTS / "lock_video.mjs"), clip, invalid, too_long],
                       check=True, timeout=15)

    def test_login_media_helper_publishes_clears_and_rejects_unsafe_inputs(self):
        helper = runpy.run_path(str(ROOT / "app/02os-login-media-helper"))
        login_dir = self.work / "var/lib/02os/login-screen"

        img_name = self.prepare(self.image, "image")
        res = helper["set_login_media"](self.root / img_name, login_dir, expected_uid=os.getuid())
        self.assertTrue(res["ok"])
        self.assertRegex(res["media"], r"^[0-9a-f]{32}\.png$")
        self.assertEqual(login_dir.stat().st_mode & 0o777, 0o755)
        self.assertEqual((login_dir / res["media"]).stat().st_mode & 0o777, 0o644)
        self.assertEqual(APP["read_login_media"](login_dir)[0], res["media"])

        for source, seconds in [(self.login_clip, 18.25), (self.clip, 20)]:
            clip = self.root / self.prepare(source, "video")
            result = helper["set_login_media"](clip, login_dir, expected_uid=os.getuid())
            name, path = APP["read_login_media"](login_dir)
            self.assertEqual(result["media"], name)
            self.assertRegex(name, r"^[0-9a-f]{32}\.webm$")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(path.read_bytes(), clip.read_bytes())
            self.assertEqual(float(probe(path)["format"]["duration"]), seconds)
        self.assertFalse((login_dir / res["media"]).exists())

        # Reject symlinks, forged magic bytes and the wrong owner.
        sym = self.work / "link.png"
        sym.symlink_to(self.root / img_name)
        fake_png = self.work / "fake.png"
        fake_png.write_bytes(b"not a png at all")
        with self.assertRaises(ValueError):
            helper["set_login_media"](sym, login_dir, expected_uid=os.getuid())
        with self.assertRaises(ValueError):
            helper["set_login_media"](fake_png, login_dir, expected_uid=os.getuid())
        with self.assertRaises(ValueError):
            helper["set_login_media"](self.root / img_name, login_dir, expected_uid=os.getuid() + 1)

        before = {p.name: p.read_bytes() for p in login_dir.iterdir()}
        audio = self.work / "audio.webm"
        generate(audio, "color=size=32x32:duration=0.5", "-f", "lavfi", "-i", "sine=duration=0.5",
                 "-c:v", "libvpx", "-c:a", "libopus")
        damaged = self.work / "damaged.webm"
        damaged.write_bytes(b"\x1a\x45\xdf\xa3invalid")
        link = self.work / "link.webm"
        link.symlink_to(clip)
        for bad in (self.over_limit, audio, damaged, link):
            with self.subTest(bad=bad.name), self.assertRaises(ValueError):
                helper["set_login_media"](bad, login_dir, expected_uid=os.getuid())
        with mock.patch("shutil.which", return_value=None), self.assertRaisesRegex(ValueError, "FFmpeg"):
            helper["set_login_media"](clip, login_dir, expected_uid=os.getuid())
        self.assertEqual(before, {p.name: p.read_bytes() for p in login_dir.iterdir()})

        cleared = helper["clear_login_media"](login_dir)
        self.assertEqual(cleared["media"], "")
        self.assertEqual(APP["read_login_media"](login_dir), ("", None))
        self.assertFalse(path.exists())
        self.assertTrue(clip.is_file())

    def test_login_video_requires_approval_and_preserves_private_clip(self):
        clip = self.root / self.prepare(self.short_clip, "video")
        helper = ROOT / "app/02os-login-media-helper"
        with mock.patch("os.geteuid", return_value=1000), mock.patch("shutil.which", return_value="pkexec"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=126)) as publish:
            ok, message = APP["apply_login_media"](clip, helper)
            self.assertFalse(ok)
            self.assertIn("cancelled", message)
            self.assertEqual(publish.call_args.args[0], ["pkexec", str(helper), "set", str(clip)])
        self.assertTrue(clip.is_file())

    @unittest.skipUnless(shutil.which("gjs"), "requires GJS")
    def test_cold_login_decoder_and_deadlines(self):
        exact = self.root / self.prepare(self.clip, "video")
        invalid = self.work / "invalid.webm"
        invalid.write_bytes(b"broken clip")
        env = dict(HOME=str(self.work), PATH="/usr/bin", XDG_RUNTIME_DIR=str(self.work),
                   GST_PLUGIN_SCANNER_1_0=str(self.work / "missing-scanner"))
        subprocess.run(["gjs", "-m", TESTS / "login_video.mjs", self.login_clip, exact,
                        self.over_limit, self.short_clip, invalid], env=env, check=True, timeout=30)

    @unittest.skipUnless(Path("/usr/lib/mutter-51/Meta-51.typelib").exists()
                         and Path("/usr/lib/gnome-shell/St-51.typelib").exists(),
                         "requires the GNOME Shell 51 test environment")
    def test_virtual_monitor_background_and_lifecycle(self):
        image = self.prepare(self.image, "image")
        video = self.prepare(self.short_clip, "video")
        login_dir = self.work / "login-screen"
        login_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        login_image = self.prepare(self.image, "image")
        login_video = self.prepare(self.login_clip, "video")
        shutil.copy2(self.root / login_image, login_dir / login_image)
        shutil.copy2(self.root / login_video, login_dir / login_video)
        subprocess.run(["glib-compile-schemas", "--strict", "--targetdir", self.work,
                        EXT / "schemas"], check=True)
        env = {
            "PATH": os.environ["PATH"], "HOME": str(self.work), "XDG_DATA_HOME": str(self.work),
            "XDG_RUNTIME_DIR": str(self.work), "GSETTINGS_BACKEND": "memory",
            "GSETTINGS_SCHEMA_DIR": str(self.work),
            "GI_TYPELIB_PATH": "/usr/lib/gnome-shell:/usr/lib/mutter-51",
            "LD_LIBRARY_PATH": "/usr/lib/gnome-shell:/usr/lib/mutter-51",
        }
        cmd = ["gjs", "-m", TESTS / "lock_background.mjs", image, video, str(login_dir), login_image, login_video]
        scanner = self.work / "delayed-scanner"
        scanner.write_text('#!/bin/sh\ntouch "$HOME/scanner-called"\nexec sleep 6\n')
        scanner.chmod(0o700)
        cold_env = dict(env, GST_PLUGIN_SCANNER_1_0=str(scanner), GST_REGISTRY=str(self.work / "cold.bin"))
        subprocess.run([*cmd, "cold-only"], env=cold_env, check=True, timeout=18)
        self.assertFalse((self.work / "scanner-called").exists())
        (login_dir / "active").unlink()
        subprocess.run(cmd, env=env, check=True, timeout=25)
        self.assertEqual((login_dir / login_video).read_bytes(), (self.root / login_video).read_bytes())
