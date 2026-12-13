"""Validation suite for 02-OS/appearance (issues #1-#10)."""

import ast
import configparser
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APPLY = ROOT / "apply.sh"
BASE = ROOT / "base"
BACKGROUNDS = BASE / "backgrounds"
EXTENSIONS = BASE / "extensions"
SCHEMAS = BASE / "schemas"
GENERATOR = BASE / "icon-generator"
LOGO = BASE / "02-logo.svg"
APPS = BASE / "icons/02-OS/scalable/apps"
GALLERY_SCRIPT = GENERATOR / "generate_html_gallery.py"
GALLERY_HTML = BASE / "02-OS-icons-preview.html"
COMPIZ_SCHEMA = "org.gnome.shell.extensions.com.github.hermes83.compiz-windows-effect.gschema.xml"
ID_RE = re.compile(r"""\bid\s*=\s*["']([^"']+)["']""")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pop_shell_content_sha256(root):
    digest = hashlib.sha256()
    files = sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.name != "PROVENANCE.md"
    )
    for path in files:
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class DconfTests(unittest.TestCase):
    def test_variant_keybindings_avoid_collisions(self):
        for variant in ("01", "02", "03"):
            with self.subTest(variant=variant):
                cfg = configparser.ConfigParser(interpolation=None)
                cfg.read(ROOT / variant / "dconf", encoding="utf-8")
                self.assertEqual(cfg["org/gnome/desktop/wm/keybindings"]["maximize"], "@as []")
                self.assertEqual(cfg["org/gnome/mutter/keybindings"]["toggle-tiled-left"], "@as []")
                self.assertEqual(cfg["org/gnome/mutter/keybindings"]["toggle-tiled-right"], "@as []")
                close = ast.literal_eval(cfg["org/gnome/desktop/wm/keybindings"]["close"])
                self.assertIn("<Alt>F4", close)
        cfg02 = configparser.ConfigParser(interpolation=None)
        cfg02.read(ROOT / "02" / "dconf", encoding="utf-8")
        self.assertEqual(
            ast.literal_eval(cfg02["org/gnome/desktop/wm/keybindings"]["close"]),
            ["<Super>q", "<Alt>F4"],
        )

    def test_merged_variant_dock_autohide_and_pop_shell_keybindings(self):
        for variant in ("01", "02", "03"):
            with self.subTest(variant=variant):
                merged = configparser.ConfigParser(interpolation=None)
                merged.read([BASE / "dconf/00-02os", ROOT / variant / "dconf"], encoding="utf-8")
                dock = merged["org/gnome/shell/extensions/dash-to-dock"]
                if dock.get("autohide") == "true":
                    self.assertEqual(
                        dock.get("dock-fixed"),
                        "false",
                        f"variant {variant} sets autohide=true without dock-fixed=false",
                    )
                wm = merged["org/gnome/desktop/wm/keybindings"]
                pop = merged["org/gnome/shell/extensions/pop-shell"]
                wm_bindings = {
                    k: ast.literal_eval(re.sub(r"^@as\s+", "", v))
                    for k, v in wm.items()
                }
                pop_bindings = {
                    k: ast.literal_eval(re.sub(r"^@as\s+", "", v))
                    for k, v in pop.items()
                    if v.startswith("[")
                }
                # Ensure no WM keybinding steals Pop Shell focus keys or duplicates another WM binding.
                seen_wm = {}
                for key, accels in wm_bindings.items():
                    for accel in accels:
                        self.assertNotIn(
                            accel,
                            seen_wm,
                            f"variant {variant} duplicate WM binding {accel}: {seen_wm.get(accel)} vs {key}",
                        )
                        seen_wm[accel] = key
                for pop_key in ("focus-left", "focus-right", "focus-up", "focus-down"):
                    if pop_key in pop_bindings:
                        for accel in pop_bindings[pop_key]:
                            self.assertNotIn(
                                accel,
                                seen_wm,
                                f"variant {variant} WM {seen_wm.get(accel)} collides with pop-shell {pop_key} ({accel})",
                            )
                self.assertEqual(wm_bindings.get("toggle-maximized"), ["<Super>m"])
                self.assertEqual(wm_bindings.get("minimize"), ["<Super>comma"])

    def test_base_00_02os_defaults_and_shortcuts(self):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(BASE / "dconf/00-02os", encoding="utf-8")
        self.assertEqual(cfg["org/gnome/desktop/interface"]["cursor-theme"], "'capitaine-cursors'")
        enabled = ast.literal_eval(cfg["org/gnome/shell"]["enabled-extensions"])
        for uuid in (
            "dash-to-dock@micxgx.gmail.com",
            "pop-shell@system76.com",
            "flourish@orsso.github.io",
            "compiz-windows-effect@hermes83.github.com",
            "02-index-phase@02os",
            "02-agent-status@02os",
            "02-shell-theme@02os",
            "02-panel-layout@02os",
            "02-snap-layout@02os",
        ):
            self.assertIn(uuid, enabled)
        dock = cfg["org/gnome/shell/extensions/dash-to-dock"]
        self.assertEqual(dock["apply-custom-theme"], "false")
        self.assertEqual(dock["custom-background-color"], "true")
        self.assertEqual(dock["customize-alphas"], "true")
        self.assertEqual(
            ast.literal_eval(cfg["org/gnome/shell/extensions/pop-shell"]["toggle-floating"]),
            ["<Super>g"],
        )
        self.assertEqual(
            ast.literal_eval(cfg["org/gnome/shell/extensions/pop-shell"]["focus-right"]),
            ["<Super>Right", "<Super>KP_Right"],
        )
        self.assertEqual(
            ast.literal_eval(cfg["org/gnome/settings-daemon/plugins/media-keys"]["screensaver"]),
            ["<Super>l"],
        )
        custom2 = cfg["org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom2"]
        self.assertEqual(custom2["command"], "'gnome-control-center'")
        self.assertEqual(custom2["binding"], "'<Super>i'")

        wm = "org/gnome/desktop/wm/keybindings"
        shell = "org/gnome/shell/keybindings"
        bindings = {(shell, f"switch-to-application-{n}"): [f"<Super>{n}"] for n in range(1, 5)}
        for section in (wm, shell):
            for key, value in cfg[section].items():
                bindings[(section, key)] = ast.literal_eval(re.sub(r"^@as\s+", "", value))
        for number in range(1, 5):
            accelerator = f"<Super>{number}"
            owners = [k for k, acc in bindings.items() if accelerator in acc]
            self.assertEqual(owners, [(wm, f"switch-to-workspace-{number}")])
            self.assertEqual(bindings[(shell, f"switch-to-application-{number}")], [])


class SchemaAndMetadataTests(unittest.TestCase):
    def test_compiz_schema_ranges_and_byte_parity(self):
        ext_schema = EXTENSIONS / "compiz-windows-effect@hermes83.github.com/schemas" / COMPIZ_SCHEMA
        base_schema = SCHEMAS / COMPIZ_SCHEMA
        self.assertEqual(ext_schema.read_bytes(), base_schema.read_bytes())
        tree = ET.parse(base_schema)
        expected_ranges = {
            "friction": (1.0, 10.0),
            "spring-k": (1.0, 10.0),
            "speedup-factor-divider": (2.0, 40.0),
            "mass": (1.0, 99.0),
            "x-tiles": (3.0, 20.0),
            "y-tiles": (3.0, 20.0),
        }
        for name, (expected_min, expected_max) in expected_ranges.items():
            with self.subTest(key=name):
                key = tree.find(f".//key[@name='{name}']")
                self.assertIsNotNone(key)
                bounds = key.find("range")
                self.assertIsNotNone(bounds)
                self.assertEqual(float(bounds.get("min")), expected_min)
                self.assertEqual(float(bounds.get("max")), expected_max)

    def test_all_extension_schemas_match_base_and_compile_strict(self):
        for schema_path in EXTENSIONS.rglob("*.gschema.xml"):
            base_copy = SCHEMAS / schema_path.name
            self.assertTrue(base_copy.is_file(), f"Missing base schema {schema_path.name}")
            self.assertEqual(schema_path.read_bytes(), base_copy.read_bytes(), schema_path.name)
        if shutil.which("glib-compile-schemas"):
            res = subprocess.run(
                ["glib-compile-schemas", "--strict", "--dry-run", str(SCHEMAS)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_extensions_declare_gnome_51_support(self):
        for meta_path in sorted(EXTENSIONS.glob("*/metadata.json")):
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertIn("51", meta["shell-version"], str(meta_path))


class BackgroundTests(unittest.TestCase):
    def test_solid_defaults_and_separate_lock_screen(self):
        for name in ("desktop.jpg", "portal-halo.png"):
            self.assertFalse((BACKGROUNDS / name).exists())
        self.assertFalse((BASE / "gnome-background-properties/02os.xml").exists())
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(BASE / "dconf/00-02os")
        for key, color in (("background", "#101722"), ("screensaver", "#000000")):
            settings = cfg[f"org/gnome/desktop/{key}"]
            self.assertEqual(settings["picture-uri"], "''")
            self.assertEqual(settings["picture-options"], "'none'")
            self.assertEqual(settings["color-shading-type"], "'solid'")
            self.assertEqual(settings["primary-color"], repr(color))
            self.assertEqual(settings["secondary-color"], repr(color))
        self.assertEqual(cfg["org/gnome/desktop/background"]["picture-uri-dark"], "''")
        ext = EXTENSIONS / "02-lock-screen@02os"
        metadata = json.loads((ext / "metadata.json").read_text())
        self.assertEqual(set(metadata["session-modes"]), {"user", "unlock-dialog", "gdm"})
        gdm_cfg = configparser.ConfigParser(interpolation=None)
        gdm_cfg.read(BASE / "dconf/gdm-00-02os-branding")
        self.assertIn("'02-lock-screen@02os'", gdm_cfg["org/gnome/shell"]["enabled-extensions"])
        schema = ET.parse(ext / "schemas" / (metadata["settings-schema"] + ".gschema.xml"))
        self.assertEqual(schema.findtext("./schema/key[@name='media']/default"), "''")


class CssTests(unittest.TestCase):
    def test_shared_gtk_window_controls_and_variant_radii(self):
        shared = (BASE / "gtk-window-controls.css").read_text(encoding="utf-8")
        self.assertIn("min-width: 24px;", shared)
        self.assertIn("min-height: 24px;", shared)
        self.assertIn(":focus-visible", shared)
        for variant, expected in (("01", "border-radius: 2px;"), ("02", "border-radius: 999px;"), ("03", "border-radius: 4px;")):
            css = (ROOT / variant / "gtk.css").read_text(encoding="utf-8")
            self.assertIn('@import url("gtk-window-controls.css");', css)
            self.assertIn(expected, css)
            self.assertNotIn("min-width:", css)
            self.assertNotIn("min-height:", css)

    def test_shell_css_rich_and_st_safe(self):
        for variant, expected_radius in (("01", "border-radius: 2px;"), ("02", "border-radius: 14px;"), ("03", "border-radius: 8px;")):
            with self.subTest(variant=variant):
                css = (ROOT / variant / "shell.css").read_text(encoding="utf-8")
                self.assertNotIn("backdrop-filter", css, "GNOME Shell St CSS does not support backdrop-filter")
                for token in (
                    "#panel",
                    "#panel.o2os-light",
                    ".o2os-bar-frosted",
                    ".o2os-bar-solid",
                    ".panel-button",
                    ".clock-display",
                    ".popup-menu-content",
                    ".quick-settings",
                    ".quick-toggle:checked",
                    ".quick-toggle-menu-button:checked",
                    ".quick-toggle-menu-button:ltr",
                    ".quick-toggle-menu-button:rtl",
                    ".quick-toggle-separator",
                    ".quick-settings-grid",
                    "-barlevel-active-background-color",
                    "#0ea5e9",
                    ".message",
                    ".popup-dialog",
                    ".window-frame",
                    "#dashtodockContainer",
                    expected_radius,
                ):
                    self.assertIn(token, css, f"variant {variant} shell.css missing {token}")
        css01 = (ROOT / "01/shell.css").read_text(encoding="utf-8")
        self.assertIn(".o2os-unified-panel", css01)
        self.assertIn(".o2os-task-dot", css01)
        css02 = (ROOT / "02/shell.css").read_text(encoding="utf-8")
        self.assertIn("border-radius: 20px;", css02)

    def test_variant_layout_dconf_contracts(self):
        expected_modes = {"01": "'unified-bottom'", "02": "'floating-dock'", "03": "'left-rail'"}
        for variant, mode in expected_modes.items():
            cfg = configparser.ConfigParser(interpolation=None)
            cfg.read(ROOT / variant / "dconf", encoding="utf-8")
            self.assertEqual(cfg["org/gnome/shell/extensions/o2os-layout"]["layout-mode"], mode)
            dock = cfg["org/gnome/shell/extensions/dash-to-dock"]
            self.assertEqual(dock["apply-custom-theme"], "false")
            self.assertEqual(dock["customize-alphas"], "true")
            self.assertIn("background-opacity", dock)
        cfg02 = configparser.ConfigParser(interpolation=None)
        cfg02.read(ROOT / "02/dconf", encoding="utf-8")
        d02 = cfg02["org/gnome/shell/extensions/dash-to-dock"]
        self.assertEqual(d02["dock-position"], "'BOTTOM'")
        self.assertEqual(d02["dock-fixed"], "false")
        self.assertEqual(d02["autohide"], "true")
        self.assertEqual(d02["extend-height"], "false")
        self.assertEqual(d02["always-center-icons"], "true")
        self.assertEqual(d02["show-show-apps-button"], "true")


class ApplyScriptTests(unittest.TestCase):
    def test_no_aerootfs_typo_and_cli_validation(self):
        apply_src = APPLY.read_text(encoding="utf-8")
        self.assertNotIn("AEROOTFS", apply_src)
        res = subprocess.run([str(APPLY)], capture_output=True, text=True, check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("AIROOTFS", res.stderr)
        res_bad = subprocess.run([str(APPLY), "04", "/tmp"], capture_output=True, text=True, check=False)
        self.assertNotEqual(res_bad.returncode, 0)
        with tempfile.TemporaryDirectory(prefix="02os-app-cli-") as tmp:
            res_conflict = subprocess.run(
                [str(APPLY), "--variant", "02", "03", tmp],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(res_conflict.returncode, 0)
        res_base_overwrite = subprocess.run(
            [str(APPLY), "02", str(ROOT / "base")],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(res_base_overwrite.returncode, 0)
        self.assertIn("Refusing to install into source directory", res_base_overwrite.stderr)

    def test_apply_all_variants_and_env_form(self):
        cases = [
            ("01", lambda d: ([str(APPLY), "01", str(d)], os.environ.copy())),
            ("02", lambda d: ([str(APPLY), str(d)], {**os.environ, "APPEARANCE_VARIANT": "02"})),
            ("03", lambda d: ([str(APPLY), "--variant", "03", "--dest", str(d)], os.environ.copy())),
        ]
        for variant, cmd_fn in cases:
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(prefix=f"02os-app-{variant}-") as tmp:
                dest = Path(tmp)
                cmd, env = cmd_fn(dest)
                res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual((dest / "etc/02os/appearance").read_text(encoding="utf-8").strip(), variant)
                self.assertFalse((dest / "usr/share/backgrounds/02os/desktop.png").exists())
                self.assertFalse((dest / "usr/share/backgrounds/02os/portal-halo.png").exists())
                self.assertFalse((dest / "usr/share/backgrounds/02os/desktop.jpg").exists())

                self.assertFalse((dest / "usr/share/gnome-background-properties/02os.xml").exists())
                lock = dest / "usr/share/gnome-shell/extensions/02-lock-screen@02os"
                self.assertTrue((lock / "player.js").is_file())
                self.assertEqual((lock / "loginVideo.js").read_bytes(),
                                 (EXTENSIONS / "02-lock-screen@02os/loginVideo.js").read_bytes())
                if shutil.which("glib-compile-schemas"):
                    self.assertTrue((lock / "schemas/gschemas.compiled").is_file())

                expected_shell = (ROOT / variant / "shell.css").read_text(encoding="utf-8")
                for rel in (
                    f"usr/share/02os/appearance/{variant}/shell.css",
                    "usr/share/gnome-shell/theme/02os/gnome-shell.css",
                    "usr/share/gnome-shell/extensions/02-shell-theme@02os/stylesheet.css",
                    "etc/skel/.config/gnome-shell/gnome-shell.css",
                ):
                    self.assertEqual((dest / rel).read_text(encoding="utf-8"), expected_shell, rel)

                dconf_base = (dest / "etc/dconf/db/local.d/00-02os").read_text(encoding="utf-8")
                for ext_uuid in ("02-shell-theme@02os", "02-panel-layout@02os", "02-snap-layout@02os", "02-lock-screen@02os"):
                    self.assertIn(f"'{ext_uuid}'", dconf_base)
                    self.assertTrue((dest / "usr/share/gnome-shell/extensions" / ext_uuid / "extension.js").is_file())

                for rel_dir in (
                    f"usr/share/02os/appearance/{variant}",
                    "etc/skel/.config/gtk-3.0",
                    "etc/skel/.config/gtk-4.0",
                ):
                    self.assertTrue((dest / rel_dir / "gtk.css").is_file())
                    self.assertTrue((dest / rel_dir / "gtk-window-controls.css").is_file())

                if shutil.which("glib-compile-schemas"):
                    self.assertTrue((dest / "usr/share/glib-2.0/schemas/gschemas.compiled").is_file())
                    for ext_with_schema in (
                        "compiz-windows-effect@hermes83.github.com",
                        "02-panel-layout@02os",
                        "02-snap-layout@02os",
                    ):
                        self.assertTrue(
                            (dest / "usr/share/gnome-shell/extensions" / ext_with_schema / "schemas/gschemas.compiled").is_file(),
                            ext_with_schema,
                        )
                if shutil.which("dconf"):
                    for db_name in ("local", "gdm"):
                        db_path = dest / "etc/dconf/db" / db_name
                        self.assertTrue(db_path.is_file())
                        self.assertEqual(db_path.read_bytes()[:8], b"GVariant")
                if shutil.which("gtk-update-icon-cache"):
                    self.assertTrue((dest / "usr/share/icons/02-OS/icon-theme.cache").is_file())

                # Validate installed GTK CSS with real GTK 3/4 CssProviders if available
                for ver, subdir in (("3.0", "gtk-3.0"), ("4.0", "gtk-4.0")):
                    check_gtk = subprocess.run(
                        [
                            sys.executable,
                            "-c",
                            (
                                f"import gi; gi.require_version('Gtk', '{ver}'); "
                                "from gi.repository import Gtk; "
                                "errs = []; p = Gtk.CssProvider(); "
                                "p.connect('parsing-error', lambda _p, _s, err: errs.append(err.message)); "
                                f"p.load_from_path({str(dest / 'etc/skel/.config' / subdir / 'gtk.css')!r}); "
                                "assert not errs, errs"
                            ),
                        ],
                        capture_output=True, text=True, check=False,
                    )
                    if "ValueError: Namespace Gtk not available" not in check_gtk.stderr:
                        self.assertEqual(check_gtk.returncode, 0, f"GTK {ver}: {check_gtk.stdout + check_gtk.stderr}")


class IconGeneratorAndGalleryTests(unittest.TestCase):
    def test_dead_scripts_and_raster_pngs_removed(self):
        self.assertFalse((GENERATOR / "build_02os_theme.py").exists())
        self.assertFalse((GENERATOR / "generate_02os_icons.py").exists())
        self.assertEqual(list((GENERATOR / "assets").glob("*.png")), [])

    def test_icons_are_pure_vector_with_trimmed_defs(self):
        icons_root = BASE / "icons/02-OS/scalable"
        for svg_path in icons_root.rglob("*.svg"):
            if svg_path.is_symlink():
                self.assertTrue(svg_path.resolve().is_file(), f"Broken symlink {svg_path}")
                continue
            text = svg_path.read_text(encoding="utf-8")
            self.assertNotIn("data:image/png", text, str(svg_path))
            ET.fromstring(text)

        trash_empty = (icons_root / "places/user-trash.svg").read_text(encoding="utf-8")
        trash_full = (icons_root / "places/user-trash-full.svg").read_text(encoding="utf-8")
        self.assertNotEqual(trash_empty, trash_full)
        self.assertTrue((icons_root / "apps/org.gnome.Settings.svg").is_symlink())

        install_svg = (icons_root / "apps/02os-install.svg").read_text(encoding="utf-8")
        self.assertNotIn('id="folder-shadow"', install_svg)
        self.assertNotIn('id="pocket-shadow"', install_svg)
        self.assertNotIn('id="glow"', install_svg)

    def test_dock_launchers_survive_regeneration(self):
        # Regenerate away from the checkout, including the browser-only path.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / GENERATOR.relative_to(ROOT)
            shutil.copytree(GENERATOR, script)
            logo = root / LOGO.relative_to(ROOT)
            logo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(LOGO, logo)
            apps = root / APPS.relative_to(ROOT)
            apps.mkdir(parents=True)
            # A rebuild over an old profile must never write through these links.
            for name, old in (("org.gnome.Console", "kitty"), ("org.gnome.Nautilus", "thunar")):
                (apps / f"{name}.svg").symlink_to(f"{old}.svg")
            for args in ([], ["--browsers-only"]):
                subprocess.run([sys.executable, str(script / "generate_full_icon_pack.py"), *args],
                               check=True, capture_output=True, timeout=60)
                for name in ("org.gnome.Console", "org.gnome.Nautilus", "org.gnome.Settings",
                             "google-chrome", "brave-browser"):
                    file = f"{name}.svg"
                    self.assertEqual((apps / file).read_bytes(), (APPS / file).read_bytes(), name)
                    self.assertNotIn("top-gloss", (apps / file).read_text(), name)
                for alias, target in (("nautilus", "org.gnome.Nautilus"),
                                      ("utilities-terminal", "org.gnome.Console"),
                                      ("org.gnome.Settings", "gnome-control-center"),
                                      ("com.google.Chrome", "google-chrome"),
                                      ("com.brave.Browser", "brave-browser")):
                    for folder in (apps, APPS):
                        self.assertEqual((folder / f"{alias}.svg").readlink(), Path(f"{target}.svg"))
                for name in ("org.gnome.Console", "org.gnome.Nautilus"):
                    self.assertFalse((apps / f"{name}.svg").is_symlink())
                for name in ("google-chrome", "brave-browser"):
                    svg = ET.parse(apps / f"{name}.svg")
                    self.assertIsNone(svg.find(".//{*}rect"))

    def test_html_gallery_matches_generator_and_is_offline_searchable(self):
        gallery = load_module("generate_html_gallery", GALLERY_SCRIPT)
        html = GALLERY_HTML.read_text(encoding="utf-8")
        self.assertEqual(html, gallery.build_gallery())
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("Arch Linux Hyprland", html)
        self.assertIn('id="gallery-search"', html)
        self.assertIn('id="gallery-filters"', html)
        ids = ID_RE.findall(html)
        self.assertGreater(len(ids), 0)
        self.assertEqual(len(ids), len(set(ids)))

    def test_icon_generator_fails_on_unwritable_target(self):
        with tempfile.TemporaryDirectory(prefix="02os-icons-fail-") as tmp:
            root = Path(tmp)
            dest_gen = root / "base/icon-generator"
            shutil.copytree(GENERATOR, dest_gen)
            shutil.copy2(BASE / "02-logo.svg", root / "base/02-logo.svg")
            (root / "base/icons").write_text("not a directory\n", encoding="utf-8")
            res = subprocess.run(
                [sys.executable, str(dest_gen / "generate_full_icon_pack.py")],
                cwd=root, capture_output=True, text=True, timeout=60, check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Error generating", res.stderr)


class JsAndProvenanceTests(unittest.TestCase):
    def test_relative_js_imports_resolve(self):
        import_re = re.compile(r"""from\s*(['"])(\.{1,2}/[^'"]+)\1""")
        scripts = sorted(EXTENSIONS.rglob("*.js"))
        self.assertGreater(len(scripts), 0)
        for path in scripts:
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in import_re.finditer(text):
                spec = match.group(2)
                target = path.parent / spec
                candidates = [target]
                if target.suffix != ".js":
                    candidates.append(Path(str(target) + ".js"))
                self.assertTrue(
                    any(candidate.is_file() for candidate in candidates),
                    f"{path.relative_to(EXTENSIONS)} imports missing {spec}",
                )

    def test_all_extension_js_pass_node_check(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required on PATH")
        for js_file in sorted(EXTENSIONS.rglob("*.js")):
            with self.subTest(file=str(js_file.relative_to(ROOT))):
                res = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_node_js_regressions(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required on PATH")
        res = subprocess.run(
            [node, str(ROOT / "tests/desktop_js_regressions.mjs")],
            cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_provenance_and_docs(self):
        manifest = json.loads((ROOT / "docs/desktop-motion-vendor.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["target_shell"], "51")
        entry = manifest["existing_extension_patches"][0]
        pop = EXTENSIONS / "pop-shell@system76.com"
        self.assertEqual(entry["uuid"], "pop-shell@system76.com")
        self.assertEqual(entry["version"], 2)
        self.assertEqual(entry["license"], "GPL-3.0-only")
        self.assertTrue((pop / entry["license_file"]).is_file())
        self.assertTrue((pop / "PROVENANCE.md").is_file())
        self.assertEqual(pop_shell_content_sha256(pop), entry["content_sha256"])
        motion_doc = (ROOT / "docs/desktop-motion.md").read_text(encoding="utf-8")
        self.assertIn("GNOME Shell 51", motion_doc)


class AppearanceAppTests(unittest.TestCase):
    def test_all_variants_default_to_right_window_buttons(self):
        for variant in ("01", "02", "03"):
            cfg = configparser.ConfigParser(interpolation=None)
            cfg.read(ROOT / variant / "dconf", encoding="utf-8")
            self.assertEqual(
                cfg["org/gnome/desktop/wm/preferences"]["button-layout"],
                "'appmenu:minimize,maximize,close'",
                f"variant {variant} should place window controls on the right by default",
            )
            dock = cfg["org/gnome/shell/extensions/dash-to-dock"]
            self.assertIn("dock-fixed", dock, f"variant {variant} must explicitly declare dock-fixed")

    def test_apply_installs_all_three_presets_and_desktop_app(self):
        with tempfile.TemporaryDirectory(prefix="02os-app-gui-") as tmp:
            dest = Path(tmp)
            res = subprocess.run([str(APPLY), "02", str(dest)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            for preset in ("01", "02", "03"):
                for fname in ("dconf", "gtk.css", "shell.css", "gtk-window-controls.css"):
                    self.assertTrue(
                        (dest / "usr/share/02os/appearance" / preset / fname).is_file(),
                        f"missing {preset}/{fname}",
                    )
            app_bin = dest / "usr/local/bin/02os-appearance"
            desktop = dest / "usr/share/applications/02os-appearance.desktop"
            self.assertTrue(app_bin.is_file() and os.access(app_bin, os.X_OK))
            self.assertTrue(desktop.is_file())
            desktop_text = desktop.read_text(encoding="utf-8")
            self.assertIn("Name=02 Appearance", desktop_text)
            self.assertIn("Exec=/usr/local/bin/02os-appearance", desktop_text)

            # Live headless switch preserves user bookmarks and switches CSS across 01, 02, 03.
            user_cfg = dest / "home-cfg"
            bookmarks = user_cfg / "gtk-3.0/bookmarks"
            bookmarks.parent.mkdir(parents=True)
            bookmarks.write_text("file:///home/user/Projects\n", encoding="utf-8")
            for preset in ("01", "03", "02"):
                run = subprocess.run(
                    [
                        sys.executable, str(app_bin),
                        "--apply", preset,
                        "--no-gsettings",
                        "--data-dir", str(dest / "usr/share/02os/appearance"),
                        "--config-dir", str(user_cfg),
                    ],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual((user_cfg / "02os/appearance").read_text(encoding="utf-8").strip(), preset)
                self.assertEqual(
                    (user_cfg / "gtk-4.0/02os-appearance.css").read_text(encoding="utf-8"),
                    (ROOT / preset / "gtk.css").read_text(encoding="utf-8"),
                )
                self.assertIn(
                    '@import url("02os-appearance.css");',
                    (user_cfg / "gtk-4.0/gtk.css").read_text(encoding="utf-8"),
                )
                self.assertEqual(
                    (user_cfg / "gnome-shell/02os-appearance.css").read_text(encoding="utf-8"),
                    (ROOT / preset / "shell.css").read_text(encoding="utf-8"),
                )
                self.assertIn(
                    '@import url("02os-appearance.css");',
                    (user_cfg / "gnome-shell/gnome-shell.css").read_text(encoding="utf-8"),
                )
            self.assertEqual(bookmarks.read_text(encoding="utf-8"), "file:///home/user/Projects\n")

    def test_preserves_user_custom_css_across_switches_and_reset(self):
        app_bin = ROOT / "app/02os-appearance"
        with tempfile.TemporaryDirectory(prefix="02os-user-css-") as tmp:
            cfg = Path(tmp) / "config"
            custom_gtk3 = "/* user gtk3 */\nwindow { color: #ff00aa; }\n"
            custom_gtk4 = "/* user gtk4 */\n@define-color user_accent #ff00aa;\nheaderbar { min-height: 44px; }\n"
            custom_shell = "/* user shell */\n#panel { font-size: 1.05em; }\n"

            for rel, content in (
                ("gtk-3.0/gtk.css", custom_gtk3),
                ("gtk-4.0/gtk.css", custom_gtk4),
                ("gnome-shell/gnome-shell.css", custom_shell),
            ):
                target = cfg / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            for preset in ("01", "02", "03", "01"):
                run = subprocess.run(
                    [
                        sys.executable, str(app_bin),
                        "--apply", preset,
                        "--css-only",
                        "--data-dir", str(ROOT),
                        "--config-dir", str(cfg),
                    ],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual((cfg / "gtk-3.0/02os-appearance.css").read_text(encoding="utf-8"), (ROOT / preset / "gtk.css").read_text(encoding="utf-8"))
                self.assertEqual((cfg / "gtk-4.0/02os-appearance.css").read_text(encoding="utf-8"), (ROOT / preset / "gtk.css").read_text(encoding="utf-8"))
                self.assertEqual((cfg / "gnome-shell/02os-appearance.css").read_text(encoding="utf-8"), (ROOT / preset / "shell.css").read_text(encoding="utf-8"))

                gtk3_text = (cfg / "gtk-3.0/gtk.css").read_text(encoding="utf-8")
                gtk4_text = (cfg / "gtk-4.0/gtk.css").read_text(encoding="utf-8")
                shell_text = (cfg / "gnome-shell/gnome-shell.css").read_text(encoding="utf-8")
                self.assertTrue(gtk3_text.endswith(custom_gtk3))
                self.assertIn('@import url("02os-appearance.css");', gtk4_text)
                self.assertTrue(gtk4_text.endswith(custom_gtk4))
                self.assertTrue(shell_text.endswith(custom_shell))

                # Real GTK 3/4 CssProvider parses the merged entrypoint without errors.
                for ver, subdir in (("3.0", "gtk-3.0"), ("4.0", "gtk-4.0")):
                    check_gtk = subprocess.run(
                        [
                            sys.executable,
                            "-c",
                            (
                                f"import gi; gi.require_version('Gtk', '{ver}'); "
                                "from gi.repository import Gtk; "
                                "errs = []; p = Gtk.CssProvider(); "
                                "p.connect('parsing-error', lambda _p, _s, err: errs.append(err.message)); "
                                f"p.load_from_path({str(cfg / subdir / 'gtk.css')!r}); "
                                "assert not errs, errs"
                            ),
                        ],
                        capture_output=True, text=True, check=False,
                    )
                    if "ValueError: Namespace Gtk not available" not in check_gtk.stderr:
                        self.assertEqual(check_gtk.returncode, 0, f"GTK {ver}: {check_gtk.stdout + check_gtk.stderr}")

            # Reset removes managed files and blocks while preserving user CSS verbatim.
            reset_run = subprocess.run(
                [
                    sys.executable, str(app_bin),
                    "--reset",
                    "--css-only",
                    "--data-dir", str(ROOT),
                    "--config-dir", str(cfg),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(reset_run.returncode, 0, reset_run.stdout + reset_run.stderr)
            self.assertFalse((cfg / "gtk-3.0/02os-appearance.css").exists())
            self.assertFalse((cfg / "gtk-4.0/02os-appearance.css").exists())
            self.assertFalse((cfg / "gnome-shell/02os-appearance.css").exists())
            self.assertEqual((cfg / "gtk-3.0/gtk.css").read_text(encoding="utf-8"), custom_gtk3)
            self.assertEqual((cfg / "gtk-4.0/gtk.css").read_text(encoding="utf-8"), custom_gtk4)
            self.assertEqual((cfg / "gnome-shell/gnome-shell.css").read_text(encoding="utf-8"), custom_shell)

            # Legacy 100%-managed files migrate cleanly and disappear on reset when no user CSS exists.
            legacy_cfg = Path(tmp) / "legacy-config"
            for rel, src in (
                ("gtk-3.0/gtk.css", ROOT / "02/gtk.css"),
                ("gtk-4.0/gtk.css", ROOT / "02/gtk.css"),
                ("gnome-shell/gnome-shell.css", ROOT / "02/shell.css"),
            ):
                p = legacy_cfg / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(src.read_bytes())

            mig = subprocess.run(
                [sys.executable, str(app_bin), "--apply", "03", "--css-only", "--data-dir", str(ROOT), "--config-dir", str(legacy_cfg)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(mig.returncode, 0, mig.stdout + mig.stderr)
            self.assertNotIn("border-radius: 999px;", (legacy_cfg / "gtk-4.0/gtk.css").read_text(encoding="utf-8"))
            self.assertIn("border-radius: 4px;", (legacy_cfg / "gtk-4.0/02os-appearance.css").read_text(encoding="utf-8"))

            clean_reset = subprocess.run(
                [sys.executable, str(app_bin), "--reset", "--css-only", "--data-dir", str(ROOT), "--config-dir", str(legacy_cfg)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(clean_reset.returncode, 0, clean_reset.stdout + clean_reset.stderr)
            self.assertFalse((legacy_cfg / "gtk-3.0/gtk.css").exists())
            self.assertFalse((legacy_cfg / "gtk-4.0/gtk.css").exists())
            self.assertFalse((legacy_cfg / "gnome-shell/gnome-shell.css").exists())

    def test_gsettings_write_failures_fail_closed_for_theme_and_keep_awake(self):
        app_bin = ROOT / "app/02os-appearance"
        with tempfile.TemporaryDirectory(prefix="02os-gsettings-fail-") as tmp:
            root_tmp = Path(tmp)
            cfg = root_tmp / "config"
            fake_bin = root_tmp / "bin"
            fake_bin.mkdir()

            # Seed initial active preset 02 using explicit --css-only.
            seed = subprocess.run(
                [sys.executable, str(app_bin), "--apply", "02", "--css-only", "--data-dir", str(ROOT), "--config-dir", str(cfg)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(seed.returncode, 0, seed.stdout + seed.stderr)
            self.assertEqual((cfg / "02os/appearance").read_text(encoding="utf-8").strip(), "02")

            # Install a failing gsettings shim on PATH.
            fake_gsettings = fake_bin / "gsettings"
            fake_gsettings.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"get\" ]; then\n"
                "  echo \"'prefer-dark'\"\n"
                "  exit 0\n"
                "fi\n"
                "echo \"cannot write key $2.$3: backend locked\" >&2\n"
                "exit 1\n",
                encoding="utf-8",
            )
            fake_gsettings.chmod(0o755)
            env_fail = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}

            # Theme apply without --css-only must fail non-zero and NOT overwrite active marker or CSS.
            bad_theme = subprocess.run(
                [sys.executable, str(app_bin), "--apply", "01", "--data-dir", str(ROOT), "--config-dir", str(cfg)],
                env=env_fail, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(bad_theme.returncode, 0)
            payload = json.loads(bad_theme.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["active_theme"], "02")
            self.assertGreater(len(payload["failed_keys"]), 0)
            self.assertIn("GSettings write failures", bad_theme.stderr)
            self.assertEqual((cfg / "02os/appearance").read_text(encoding="utf-8").strip(), "02")
            self.assertEqual(
                (cfg / "gtk-4.0/02os-appearance.css").read_text(encoding="utf-8"),
                (ROOT / "02/gtk.css").read_text(encoding="utf-8"),
            )

            # Explicit --css-only still succeeds cleanly even with failing gsettings.
            css_only = subprocess.run(
                [sys.executable, str(app_bin), "--apply", "01", "--css-only", "--data-dir", str(ROOT), "--config-dir", str(cfg)],
                env=env_fail, capture_output=True, text=True, check=False,
            )
            self.assertEqual(css_only.returncode, 0, css_only.stdout + css_only.stderr)
            css_payload = json.loads(css_only.stdout)
            self.assertTrue(css_payload["ok"])
            self.assertTrue(css_payload["css_only"])
            self.assertEqual((cfg / "02os/appearance").read_text(encoding="utf-8").strip(), "01")

            # Keep Awake with failing gsettings must exit non-zero and NEVER report keep_awake=true.
            bad_awake = subprocess.run(
                [sys.executable, str(app_bin), "--keep-awake", "on", "--config-dir", str(cfg)],
                env=env_fail, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(bad_awake.returncode, 0)
            awake_payload = json.loads(bad_awake.stdout)
            self.assertFalse(awake_payload["ok"])
            self.assertFalse(awake_payload["keep_awake"])
            self.assertEqual(len(awake_payload["failed_keys"]), 4)
            self.assertIn("GSettings write failures", bad_awake.stderr)

            # Passing gsettings shim commits active marker and reports success.
            fake_gsettings.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"get\" ]; then\n"
                "  echo \"'prefer-dark'\"\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            good_theme = subprocess.run(
                [sys.executable, str(app_bin), "--apply", "03", "--data-dir", str(ROOT), "--config-dir", str(cfg)],
                env=env_fail, capture_output=True, text=True, check=False,
            )
            self.assertEqual(good_theme.returncode, 0, good_theme.stdout + good_theme.stderr)
            good_payload = json.loads(good_theme.stdout)
            self.assertTrue(good_payload["ok"])
            self.assertEqual(good_payload["active_theme"], "03")
            self.assertEqual((cfg / "02os/appearance").read_text(encoding="utf-8").strip(), "03")

            good_awake = subprocess.run(
                [sys.executable, str(app_bin), "--keep-awake", "on", "--config-dir", str(cfg)],
                env=env_fail, capture_output=True, text=True, check=False,
            )
            self.assertEqual(good_awake.returncode, 0, good_awake.stdout + good_awake.stderr)
            good_awake_payload = json.loads(good_awake.stdout)
            self.assertTrue(good_awake_payload["ok"])
            self.assertTrue(good_awake_payload["keep_awake"])

    def test_no_third_party_os_brand_names_and_valid_gtk4_css(self):
        app_path = ROOT / "app/02os-appearance"
        desktop_path = ROOT / "app/02os-appearance.desktop"
        readme_path = ROOT / "README.md"
        forbidden = re.compile(r"\b(microsoft windows|macos|mac os|os x|ubuntu)\b", re.IGNORECASE)
        for path in (app_path, desktop_path, readme_path):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(forbidden.search(text), f"forbidden OS brand name in {path.name}")
        for scan_root in (
            ROOT / "01",
            ROOT / "02",
            ROOT / "03",
            EXTENSIONS / "02-shell-theme@02os",
            EXTENSIONS / "02-panel-layout@02os",
            EXTENSIONS / "02-snap-layout@02os",
            SCHEMAS / "org.gnome.shell.extensions.o2os-layout.gschema.xml",
            SCHEMAS / "org.gnome.shell.extensions.o2os-snap.gschema.xml",
        ):
            files = [scan_root] if scan_root.is_file() else [p for p in scan_root.rglob("*") if p.is_file()]
            for fpath in files:
                text = fpath.read_text(encoding="utf-8", errors="replace")
                self.assertIsNone(
                    forbidden.search(text),
                    f"forbidden OS brand name in {fpath.relative_to(ROOT)}",
                )

        # Desktop entry icon matches shipped logo asset
        self.assertIn("Icon=02os-logo", desktop_path.read_text(encoding="utf-8"))
        self.assertTrue((BASE / "hicolor/02os-logo.svg").is_file())
        self.assertTrue((BASE / "pixmaps/02os-logo.svg").is_file())

        # Validate Python syntax and APP_CSS against real GTK 4 if installed.
        app_src = app_path.read_text(encoding="utf-8")
        tree = ast.parse(app_src)
        import importlib.machinery
        loader = importlib.machinery.SourceFileLoader("o2os_appearance_test", str(app_path))
        spec = importlib.util.spec_from_loader("o2os_appearance_test", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        self.assertEqual(mod.button_side_from_layout("appmenu:minimize,maximize,close"), "right")
        self.assertEqual(mod.button_side_from_layout("close,minimize,maximize:"), "left")
        self.assertEqual(mod.layout_for_side("right"), "appmenu:minimize,maximize,close")
        self.assertEqual(mod.layout_for_side("left"), "close,minimize,maximize:")
        self.assertEqual(mod._esc("Taskbar & Dock <01>"), "Taskbar &amp; Dock &lt;01&gt;")

        # AST guard: every PreferencesGroup and row title/description/subtitle must escape markup
        markup_strings = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Attribute) and fn.attr == "PreferencesGroup":
                    for kw in node.keywords:
                        if kw.arg in ("title", "description") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            self.assertNotIn("&", kw.value.value.replace("&amp;", ""), f"unescaped & in PreferencesGroup.{kw.arg}: {kw.value.value!r}")
                            markup_strings.append(kw.value.value)
                elif isinstance(fn, ast.Name) and fn.id == "make_group":
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            markup_strings.append(mod._esc(arg.value))
                    for kw in node.keywords:
                        if kw.arg in ("title", "description") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            markup_strings.append(mod._esc(kw.value.value))
                elif isinstance(fn, ast.Name) and fn.id == "_esc":
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        markup_strings.append(mod._esc(node.args[0].value))
                elif isinstance(fn, ast.Attribute) and fn.attr in ("ActionRow", "SwitchRow", "ComboRow", "SpinRow"):
                    for kw in node.keywords:
                        if kw.arg in ("title", "subtitle") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            self.assertNotIn("&", kw.value.value.replace("&amp;", ""), f"unescaped & in {fn.attr}.{kw.arg}: {kw.value.value!r}")
                            markup_strings.append(kw.value.value)
                elif isinstance(fn, ast.Attribute) and fn.attr in ("set_title", "set_subtitle"):
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        self.assertNotIn("&", node.args[0].value.replace("&amp;", ""), f"unescaped & in {fn.attr}: {node.args[0].value!r}")
                        markup_strings.append(node.args[0].value)
        self.assertGreater(len(markup_strings), 20)

        check_pango = subprocess.run(
            [
                sys.executable, "-c",
                (
                    "import json, sys, gi; gi.require_version('Pango', '1.0'); "
                    "from gi.repository import Pango; "
                    "items = json.loads(sys.stdin.read()); "
                    "[Pango.parse_markup(s, -1, '\\0') for s in items]"
                ),
            ],
            input=json.dumps(markup_strings),
            capture_output=True, text=True, check=False,
        )
        if "ValueError: Namespace Pango not available" not in check_pango.stderr:
            self.assertEqual(check_pango.returncode, 0, check_pango.stdout + check_pango.stderr)

        check_css = subprocess.run(
            [
                sys.executable, "-c",
                (
                    "import importlib.machinery, importlib.util, gi; gi.require_version('Gtk', '4.0'); "
                    "from gi.repository import Gtk; "
                    f"loader = importlib.machinery.SourceFileLoader('m', {str(app_path)!r}); "
                    "spec = importlib.util.spec_from_loader('m', loader); "
                    "m = importlib.util.module_from_spec(spec); loader.exec_module(m); "
                    "errs = []; p = Gtk.CssProvider(); "
                    "p.connect('parsing-error', lambda _p, _s, err: errs.append(err.message)); "
                    "p.load_from_string(m.APP_CSS); assert not errs, errs"
                ),
            ],
            capture_output=True, text=True, check=False,
        )
        if "ValueError: Namespace Gtk not available" not in check_css.stderr:
            self.assertEqual(check_css.returncode, 0, check_css.stdout + check_css.stderr)

    def test_sibling_02os_status_extensions_syntax_and_schema(self):
        ext_root = ROOT.parent / "02_OS/profile/airootfs/usr/share/gnome-shell/extensions"
        agent_dir = ext_root / "02-agent-status@02os"
        index_dir = ext_root / "02-index-phase@02os"
        if not agent_dir.is_dir() or not index_dir.is_dir():
            return
        node = shutil.which("node")
        self.assertIsNotNone(node)
        for js_file in sorted(list(agent_dir.rglob("*.js")) + list(index_dir.rglob("*.js"))):
            res = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, f"{js_file.name}: {res.stdout + res.stderr}")
        if shutil.which("glib-compile-schemas"):
            res = subprocess.run(
                ["glib-compile-schemas", "--strict", "--dry-run", str(agent_dir / "schemas")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        schema_xml = (agent_dir / "schemas/org.gnome.shell.extensions.02-agent-status.gschema.xml").read_text(encoding="utf-8")
        tree = ET.fromstring(schema_xml)
        key = tree.find(".//key[@name='compact-indicator']")
        self.assertIsNotNone(key)
        self.assertEqual(key.get("type"), "b")
        self.assertEqual(key.findtext("default").strip(), "true")

    def test_apply_enforces_no_preserve_ownership_and_safe_modes(self):
        text = APPLY.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if re.search(r"\bcp\s+-[a-zA-Z]*a", stripped):
                self.assertIn(
                    "--no-preserve=ownership",
                    stripped,
                    f"apply.sh:{lineno} preserves source ownership via cp -a: {stripped}",
                )
        with tempfile.TemporaryDirectory(prefix="02os-apply-perms-") as tmp:
            dest = Path(tmp)
            unrelated_schema = dest / "usr/share/glib-2.0/schemas/org.example.unrelated.gschema.xml"
            unrelated_schema.parent.mkdir(parents=True, exist_ok=True)
            unrelated_schema.write_text(
                '<?xml version="1.0" encoding="UTF-8"?><schemalist></schemalist>\n',
                encoding="utf-8",
            )
            unrelated_schema.chmod(0o640)

            res = subprocess.run(
                ["bash", str(APPLY), "02", str(dest)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(unrelated_schema.stat().st_mode & 0o777, 0o640)
            for rel in (
                "usr/local/bin/02os-appearance",
                "usr/local/libexec/02os-login-media-helper",
            ):
                self.assertEqual((dest / rel).stat().st_mode & 0o777, 0o755, rel)
            for rel in (
                "usr/share/polkit-1/actions/xyz.o2os.LoginScreenMedia.policy",
                "usr/share/applications/02os-appearance.desktop",
                "etc/02os/appearance",
                "etc/dconf/db/local.d/00-02os",
                "etc/dconf/db/gdm.d/00-02os-branding",
            ):
                self.assertEqual((dest / rel).stat().st_mode & 0o777, 0o644, rel)
            for root_dir in (
                dest / "usr/share/02os/appearance",
                dest / "usr/share/gnome-shell/extensions/02-lock-screen@02os",
                dest / "usr/share/icons/02-OS",
            ):
                for entry in [root_dir, *root_dir.rglob("*")]:
                    if entry.is_symlink():
                        continue
                    mode = entry.stat().st_mode & 0o777
                    self.assertEqual(mode & 0o022, 0, f"group/world writable: {entry} ({oct(mode)})")


if __name__ == "__main__":
    unittest.main()
