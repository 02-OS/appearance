"""Exercise the installed application's settings logic without a desktop session."""

from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
APP = runpy.run_path(str(ROOT / "app/02os-appearance"))["apply_theme"].__globals__


class ControlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name)

    def test_reset_fills_shared_defaults_without_changing_normal_theme_switches(self):
        def apply(theme, reset):
            writes = {}

            def write(schema, key, value):
                writes[schema, key] = value
                return True, ""

            with patch.dict(APP, gsettings_set_checked=write, trigger_shell_theme_reload=lambda: True,
                            gsettings_get_raw=lambda *_: "false"), patch("shutil.which", return_value=None):
                result = APP["apply_theme"](theme, ROOT, self.config, reset_defaults=reset)
            self.assertTrue(result["ok"])
            return writes

        for theme in APP["VALID_THEMES"]:
            with self.subTest(theme=theme):
                changes = apply(theme, False)
                reset = apply(theme, True)
                self.assertNotIn((APP["SCHEMA_DOCK"], "show-trash"), changes)
                for key in ("show-trash", "show-mounts", "show-show-apps-button"):
                    self.assertEqual(reset[APP["SCHEMA_DOCK"], key], "true")
                self.assertEqual(reset[APP["SCHEMA_INTERFACE"], "clock-show-seconds"], "false")
                self.assertEqual(reset[APP["SCHEMA_AGENT"], "compact-indicator"], "true")
                for key, value in changes.items():
                    self.assertEqual(reset[key], value)

    def test_keep_awake_round_trip_preserves_custom_power_rules(self):
        original = {
            "sleep-inactive-ac-type": "'nothing'",
            "sleep-inactive-battery-type": "'hibernate'",
            "idle-delay": "uint32 900",
            "idle-dim": "true",
        }
        state = original.copy()

        def write(_schema, key, value):
            state[key] = f"uint32 {value}" if key == "idle-delay" else value
            return True, ""

        with patch.dict(APP, gsettings_get_raw=lambda _, k: state[k], gsettings_set_checked=write):
            for _ in range(2):
                self.assertTrue(APP["set_keep_awake"](True, self.config)["ok"])
                self.assertEqual(state["idle-delay"], "uint32 0")
                self.assertEqual(state["idle-dim"], "false")
            self.assertTrue(APP["set_keep_awake"](False, self.config)["ok"])
        self.assertEqual(state, original)

    def test_power_switches_restore_independently_and_respect_manual_changes(self):
        override = APP["power_override"]
        original = {**APP["POWER_DEFAULTS"], "idle-delay": 1200}
        awake = override(True, original, self.config)
        blank = override(True, {"idle-delay": 600}, self.config)
        self.assertEqual(override(False, blank, self.config)["idle-delay"], 600)
        self.assertEqual(override(False, awake, self.config), original)
        awake["idle-delay"] = 1800
        self.assertEqual(override(False, awake, self.config)["idle-delay"], 1800)

    def test_invalid_restore_values_fall_back_to_defaults(self):
        folder = self.config / "02os"
        folder.mkdir()
        for text in ('{"idle-delay": -1}', '{"idle-delay": false}', 'invalid', 'null'):
            (folder / "idle-delay.json").write_text(text)
            target = APP["power_override"](False, {"idle-delay": 0}, self.config)
            self.assertEqual(target["idle-delay"], 300)


@unittest.skipUnless(shutil.which("glib-compile-schemas"), "requires GLib schemas")
class WindowControlTests(unittest.TestCase):
    """Run the real handlers against an in-memory settings backend and widget spies."""

    @classmethod
    def setUpClass(cls):
        from gi.repository import Gio

        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for schema in (ROOT / "base/schemas").glob("*.xml"):
            shutil.copyfile(schema, cls.root / schema.name)
        # CI may lack Mutter and Shell. Supply only the system keys we exercise.
        (cls.root / "desktop.gschema.xml").write_text("""
            <schemalist>
              <schema id="org.gnome.shell" path="/org/gnome/shell/">
                <key name="disable-user-extensions" type="b"><default>false</default></key>
                <key name="enabled-extensions" type="as"><default>[]</default></key>
                <key name="disabled-extensions" type="as"><default>[]</default></key>
              </schema>
              <schema id="org.gnome.mutter" path="/org/gnome/mutter/">
                <key name="dynamic-workspaces" type="b"><default>true</default></key>
                <key name="edge-tiling" type="b"><default>true</default></key>
              </schema>
              <schema id="org.gnome.desktop.wm.preferences" path="/org/gnome/desktop/wm/preferences/">
                <key name="num-workspaces" type="i"><default>4</default></key>
                <key name="button-layout" type="s"><default>':close'</default></key>
              </schema>
            </schemalist>
        """)
        subprocess.run(["glib-compile-schemas", "--strict", tmp.name], check=True)
        cls.source = Gio.SettingsSchemaSource.new_from_directory(tmp.name, None, False)

    def setUp(self):
        from gi.repository import Gio, GLib

        class Application:
            def __init__(self, **kwargs):
                pass

            def run(self, _args):
                self.do_activate()
                return self._win

        class Window(Application):
            def __getattr__(self, name):
                return Mock(name=name)

        # No display, live session bus, real user settings or privileged helpers.
        repo = Mock()
        self.widgets = repo
        repo.Adw.Application = Application
        repo.Adw.ApplicationWindow = Window
        repo.Gtk.Box.return_value.get_first_child.return_value = None
        for constructor in (repo.Adw.SwitchRow, repo.Adw.ComboRow, repo.Adw.SpinRow.new_with_range,
                            repo.Adw.PreferencesGroup, repo.Adw.ActionRow):
            constructor.side_effect = lambda *a, **kw: Mock()
        backend = Gio.memory_settings_backend_new()
        repo.Gio.SettingsSchemaSource.get_default.return_value.lookup.side_effect = lambda name, _: name

        def open_settings(name, *_):
            schema = self.source.lookup(name, False)
            return Gio.Settings.new_full(schema, backend, None) if schema else None

        repo.Gio.Settings.new_full.side_effect = open_settings
        repo.GLib.Variant = GLib.Variant
        repo.GLib.get_user_data_dir.return_value = str(self.root)
        self.enterContext(patch.dict(sys.modules, {"gi": Mock(), "gi.repository": repo}))
        self.enterContext(patch.dict(APP, get_auto_tiling_live=lambda _: False))
        self.win = APP["launch_gui"](ROOT, self.root)
        self.win._s_shell.set_strv("enabled-extensions", [
            APP["EXT_DOCK"], APP["EXT_PANEL_LAYOUT"], APP["EXT_FLOURISH"], APP["EXT_COMPIZ"],
        ])
        self.win._sync_from_system()

    def test_both_login_video_controls_request_publication_without_changing_lock(self):
        win = self.win
        self.widgets.Gtk.Button.return_value.connect.assert_any_call(
            "clicked", win._choose_lock_media, "video", "login")
        with tempfile.TemporaryDirectory() as directory:
            win._lock_dir = Path(directory) / "lock"
            win._login_dir = Path(directory) / "login"
            win._lock_dir.mkdir()
            private = win._lock_dir / ("a" * 32 + ".webm")
            private.write_bytes(b"private")
            win._s_lock.set_string("media", private.name)
            win._refresh_lock_preview()
            win._login_match_btn.set_sensitive.assert_called_with(True)
            dialog = Mock()
            dialog.open_finish.return_value.get_path.return_value = "source.mp4"
            staged = win._lock_dir / ".login-staging" / ("b" * 32 + ".webm")

            def prepare(source, kind, destination):
                self.assertEqual((source, kind, destination), ("source.mp4", "video", staged.parent))
                destination.mkdir()
                staged.write_bytes(b"direct")
                return staged.name

            publish = Mock(return_value=(True, ""))
            with patch.dict(APP, prepare_lock_media=prepare, apply_login_media=publish), \
                    patch("threading.Thread") as thread:
                thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
                win._lock_file_chosen(dialog, None, ("video", "login"))
                publish.assert_called_once_with(staged)
                self.assertFalse(staged.exists())
                win._on_match_lock_to_login(None)
                publish.assert_called_with(private)
                self.assertEqual(publish.call_count, 2)
            self.assertEqual(win._s_lock.get_string("media"), private.name)
            self.assertEqual(private.read_bytes(), b"private")

    def test_unified_bar_and_standalone_dock_keep_independent_centering(self):
        win = self.win
        win._s_dock.set_boolean("always-center-icons", False)
        win._s_layout.set_boolean("center-taskbar-apps", True)
        win._layout_mode_row.get_selected.return_value = 0
        win._on_layout_mode_changed(win._layout_mode_row, None)
        win._sync_from_system()
        win._dock_center_row.set_active.assert_called_with(True)
        win._dock_pos_row.set_visible.assert_called_with(False)
        win._dock_glass_group.set_visible.assert_called_with(False)
        win._dock_util_group.set_visible.assert_called_with(False)
        win._taskbar_height_row.set_visible.assert_called_with(True)
        win._dock_center_row.get_active.return_value = False
        win._on_dock_center_toggled(win._dock_center_row, None)
        self.assertFalse(win._s_layout.get_boolean("center-taskbar-apps"))

    def test_layout_transitions_and_intellihide(self):
        win = self.win
        for index, position, fixed in [(2, "LEFT", True), (1, "BOTTOM", False)]:
            win._layout_mode_row.get_selected.return_value = index
            win._on_layout_mode_changed(win._layout_mode_row, None)
            win._sync_from_system()
            self.assertEqual(win._s_dock.get_string("dock-position"), position)
            self.assertEqual(win._s_dock.get_boolean("dock-fixed"), fixed)
            self.assertEqual(win._s_dock.get_boolean("autohide"), not fixed)
            win._dock_intellihide_row.set_active.assert_called_with(not fixed)
            win._taskbar_height_row.set_visible.assert_called_with(False)
        win._dock_autohide_row.get_active.return_value = False
        win._on_dock_autohide_toggled(win._dock_autohide_row, None)
        win._sync_from_system()
        win._dock_intellihide_row.set_active.assert_called_with(False)
        win._dock_intellihide_row.set_sensitive.assert_called_with(False)

    def test_fixed_workspaces_and_disabled_extensions(self):
        win = self.win
        win._workspaces_row.get_value.return_value = 6
        win._on_workspaces_changed(win._workspaces_row, None)
        self.assertFalse(win._s_mutter.get_boolean("dynamic-workspaces"))
        self.assertEqual(win._s_wm.get_int("num-workspaces"), 6)
        win._s_shell.set_boolean("disable-user-extensions", True)
        win._sync_from_system()
        for row in (win._flourish_row, win._compiz_row):
            row.set_active.assert_called_with(False)
            row.set_sensitive.assert_called_with(False)

    def test_failed_grouped_write_leaves_prior_values_intact(self):
        win = self.win
        win._schedule_sync = Mock()
        for locked in (True, False):
            with self.subTest(locked=locked):
                mutter = Mock(wraps=win._s_mutter)
                mutter.is_writable.return_value = not locked
                mutter.set_value.return_value = False
                self.assertFalse(win._set_group("Fixed Workspaces", [
                    (win._s_wm, "num-workspaces", 6),
                    (mutter, "dynamic-workspaces", False),
                ]))
                self.assertEqual(win._s_wm.get_int("num-workspaces"), 4)
                self.assertIsNone(win._s_wm.get_user_value("num-workspaces"))
                self.assertTrue(win._s_mutter.get_boolean("dynamic-workspaces"))
                # Both writes and rollback can notify the settings watchers.
                win._schedule_sync.assert_called()
                win._schedule_sync.reset_mock()

    def test_motion_respects_disabled_list_and_accessibility(self):
        win = self.win
        win._anim_row.get_active.return_value = True
        win._s_shell.set_strv("disabled-extensions", [APP["EXT_FLOURISH"]])
        win._sync_from_system()
        win._flourish_row.set_active.assert_called_with(False)
        win._compiz_row.set_active.assert_called_with(True)
        win._s_a11y = Mock()
        win._s_a11y.get_string.return_value = "reduce"
        win._sync_from_system()
        win._compiz_row.set_sensitive.assert_called_with(False)
        win._compiz_row.set_active.assert_called_with(False)
