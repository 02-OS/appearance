// Real Mutter, St, Clutter, Gio.Settings and GStreamer with a test dialog.
// Do not start a GNOME login session or attach to a running user's desktop.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import St from 'gi://St';

import {LockBackground} from '../base/extensions/02-lock-screen@02os/background.js';
import {LoginVideo} from '../base/extensions/02-lock-screen@02os/loginVideo.js';

const Signals = GObject.registerClass({
    Signals: {'updated': {}, 'monitors-changed': {}},
}, class Signals extends GObject.Object {});
// The virtual Mutter backend has no desktop IME for the editable test prompt.
const TestInputMethod = GObject.registerClass(class TestInputMethod extends Clutter.InputMethod {
    vfunc_focus_in() {}
    vfunc_focus_out() {}
    vfunc_reset() {}
    vfunc_set_cursor_location() {}
    vfunc_set_surrounding() {}
    vfunc_update_content_hints() {}
    vfunc_update_content_purpose() {}
    vfunc_filter_key_event() { return false; }
});

function check(value, description) {
    if (!value)
        throw new Error(description);
}

function writeText(path, text) {
    Gio.File.new_for_path(path).replace_contents(
        new TextEncoder().encode(text),
        null,
        false,
        Gio.FileCreateFlags.REPLACE_DESTINATION,
        null
    );
}

function waitUntil(ready) {
    const loop = new GLib.MainLoop(null, false);
    const deadline = GLib.get_monotonic_time() + 4 * GLib.USEC_PER_SEC;
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 20, () => {
        if (!ready() && GLib.get_monotonic_time() < deadline)
            return GLib.SOURCE_CONTINUE;
        loop.quit();
        return GLib.SOURCE_REMOVE;
    });
    loop.run();
    check(ready(), 'Timed out waiting for background state');
}

function waitForFrame(background) {
    waitUntil(() => background._content);
    check(background._content instanceof St.ImageContent, 'No frame on the virtual monitor');
}

function coldGreeter(bg, shell, stage, prompt, active, video) {
    const update = name => {
        writeText(active, `${name}\n`);
        shell.sessionMode.emit('updated');
    };
    const broken = 'd'.repeat(32) + '.webm';
    update(broken);
    check(!bg._layer, 'Missing media created a layer');
    const badPath = GLib.build_filenamev([ARGV[2], broken]);
    writeText(badPath, 'corrupt');
    update(broken);
    waitUntil(() => !bg._video);
    check(!bg._player && !bg._content && !bg._screens[0].get_n_children() &&
        bg._screens[0].style.includes('#000000'), 'Failed decode did not return to black');

    const link = 'e'.repeat(32) + '.webm';
    Gio.File.new_for_path(GLib.build_filenamev([ARGV[2], link])).make_symbolic_link(video, null);
    for (const name of [link, '../' + video, 'x'.repeat(1024)]) {
        update(name);
        check(!bg._layer, 'Unsafe selector created a layer');
    }
    const start = GLib.get_monotonic_time();
    update(video);
    waitForFrame(bg);
    print(`Cold first frame after ${Math.round((GLib.get_monotonic_time() - start) / 1000)} ms`);
    check(!imports.gi.Gst.is_initialized(), 'GDM initialized GStreamer');

    // Keep a real Clutter text field usable while a probe cannot make progress.
    // Simulate the session handoff before the five-second startup deadline.
    const spawn = LoginVideo.prototype._spawn;
    LoginVideo.prototype._spawn = function () {
        return spawn.call(this, ['/usr/bin/sleep', '15']);
    };
    try {
        const started = GLib.get_monotonic_time();
        shell.layoutManager.emit('monitors-changed');
        waitUntil(() => bg._player);
        const player = bg._player;
        const worker = player._child;
        check(worker && !bg._content && stage.get_key_focus() === prompt,
            'Pending probe stole focus');
        prompt.insert_text('test', 0);
        check(prompt.get_text() === 'test', 'Prompt did not accept input');
        shell.sessionMode.currentMode = 'user';
        shell.sessionMode.isGreeter = false;
        shell.sessionMode.emit('updated');
        check(!bg._layer && !bg._player && !player._deadline, 'Pending probe survived sign-in');
        waitUntil(() => !worker.get_identifier());
        check(GLib.get_monotonic_time() - started < 2 * GLib.USEC_PER_SEC,
            'Sign-in waited for the stalled probe');
    } finally {
        LoginVideo.prototype._spawn = spawn;
    }
}

function exercise(stage) {
    stage.context.get_backend().set_input_method(new TestInputMethod());
    const settings = new Gio.Settings({schema_id: 'org.gnome.shell.extensions.o2os-lock-screen'});
    check(settings.get_string('media') === '', 'Fresh settings must be solid black');
    const loginDir = ARGV[2];
    const loginImage = ARGV[3];
    const loginVideo = ARGV[4];
    const active = GLib.build_filenamev([loginDir, 'active']);

    const dialog = new St.Widget({width: 1280, height: 720});
    stage.add_child(dialog);
    dialog._backgroundGroup = new Clutter.Actor();
    dialog.add_child(dialog._backgroundGroup);
    const controls = new Clutter.Actor({reactive: true});
    dialog.add_child(controls);

    const gdmGroup = new St.Widget({width: 1280, height: 720});
    stage.add_child(gdmGroup);
    const loginDialog = new Clutter.Text({reactive: true, editable: true});
    gdmGroup.add_child(loginDialog);
    stage.show();

    const shell = {
        sessionMode: new Signals(),
        screenShield: {_dialog: dialog, _lockDialogGroup: gdmGroup},
        layoutManager: new Signals(),
    };
    shell.layoutManager.monitors = [{x: 0, y: 0, width: 1280, height: 720}];
    const bg = new LockBackground(shell, stage, settings, loginDir);
    try {
        check(!bg._layer, 'Desktop was modified');
        // Greeter with no admin-published login media must stay untouched black
        // even if a user configured private unlock-dialog media.
        settings.set_string('media', ARGV[0]);
        shell.sessionMode.currentMode = 'unlock-dialog';
        shell.sessionMode.isGreeter = true;
        shell.sessionMode.emit('updated');
        check(!bg._layer, 'Sign-in screen was modified in unlock-dialog greeter state');
        shell.sessionMode.currentMode = 'gdm';
        shell.sessionMode.isGreeter = true;
        shell.sessionMode.emit('updated');
        check(!bg._layer, 'Default GDM must remain untouched solid black when no login media is published');

        // Cold GDM must not inherit GStreamer initialization from Super+L.
        loginDialog.grab_key_focus();
        if (ARGV[5] === 'cold-only') {
            coldGreeter(bg, shell, stage, loginDialog, active, loginVideo);
            return;
        }
        writeText(active, `${loginVideo}\n`);
        shell.sessionMode.emit('updated');
        waitForFrame(bg);
        check(bg._player instanceof LoginVideo && bg._video === `${loginDir}/${loginVideo}`,
            'Did not use the published WebM');
        check(gdmGroup.get_first_child() === bg._layer && !bg._layer.reactive &&
            !bg._screens[0].reactive && stage.get_key_focus() === loginDialog,
            'GDM lost focus or the background covered its prompt');
        const firstPlayer = bg._player;
        gdmGroup.hide();
        check(!bg._player && !bg._content && !firstPlayer._child && !firstPlayer._deadline,
            'Hidden GDM video kept playing');
        gdmGroup.show();
        waitForFrame(bg);
        const secondPlayer = bg._player;
        shell.layoutManager.monitors = [
            {x: 0, y: 0, width: 640, height: 720},
            {x: 640, y: 0, width: 640, height: 720},
        ];
        shell.layoutManager.emit('monitors-changed');
        waitForFrame(bg);
        check(!secondPlayer._child && bg._screens.length === 2 &&
            bg._screens.every(s => s.get_first_child().content === bg._content),
            'Display changes must stop the old process and share the new video');
        check(!imports.gi.Gst.is_initialized(), 'GDM initialized GStreamer');
        shell.layoutManager.monitors = [{x: 0, y: 0, width: 1280, height: 720}];
        settings.set_string('media', '');

        // Standard unlock-dialog lifecycle
        shell.sessionMode.currentMode = 'unlock-dialog';
        shell.sessionMode.isGreeter = false;
        shell.sessionMode.emit('updated');
        check(dialog.get_child_at_index(1) === bg._layer && dialog.get_last_child() === controls,
            'Incorrect layer order');
        const screen = bg._screens[0];
        check(!screen.reactive && !bg._layer.reactive && !screen.get_n_children() &&
            screen.style.includes('#000000') && !bg._player, 'Expected solid black');
        settings.set_string('media', ARGV[0]);
        check(bg._screens[0].get_first_child()?.style.includes(ARGV[0]), 'Missing picture');
        settings.set_string('media', 'c'.repeat(32) + '.png');
        check(!bg._screens[0].get_n_children(), 'Missing media must fall back to black');
        settings.set_string('media', ARGV[1]);
        waitForFrame(bg);
        dialog.hide();
        check(!bg._player && !bg._content, 'Hidden video kept playing');
        dialog.show();
        waitForFrame(bg);
        shell.layoutManager.monitors = [
            {x: 0, y: 0, width: 640, height: 720},
            {x: 640, y: 0, width: 640, height: 720},
        ];
        shell.layoutManager.emit('monitors-changed');
        waitForFrame(bg);
        check(bg._screens.length === 2 && bg._screens.every(s =>
            s.get_first_child().content === bg._content), 'Expected a single shared video');
        settings.set_string('media', '');
        check(!bg._player && bg._screens.every(s => s.get_n_children() === 0), 'Reset failed');
        settings.set_string('media', ARGV[1]);
        waitForFrame(bg);
        shell.sessionMode.currentMode = 'user';
        shell.sessionMode.emit('updated');
        check(!bg._player && !bg._dialog && !bg._signals.length, 'Playback survived unlock');

        // The greeter can still show a published image.
        shell.layoutManager.monitors = [{x: 0, y: 0, width: 1280, height: 720}];
        writeText(active, `${loginImage}\n`);
        shell.sessionMode.currentMode = 'gdm';
        shell.sessionMode.isGreeter = true;
        shell.sessionMode.emit('updated');
        check(gdmGroup.get_child_at_index(0) === bg._layer && gdmGroup.get_last_child() === loginDialog,
            'GDM background layer must sit strictly below LoginDialog');
        check(bg._screens[0].get_first_child()?.style.includes(loginImage),
            'Missing GDM login-screen picture');
        // Late child insertion must still keep bg._layer at index 0.
        const lateChild = new Clutter.Actor();
        gdmGroup.insert_child_at_index(lateChild, 0);
        check(gdmGroup.get_child_at_index(0) === bg._layer,
            'GDM background layer did not remain at index 0 after child-added');
        lateChild.destroy();

        writeText(active, `${loginVideo}\n`);
        shell.layoutManager.emit('monitors-changed');
        waitForFrame(bg);
        const playback = bg._player;
        shell.sessionMode.emit('updated');
        check(bg._player === playback, 'A repeated mode update restarted login playback');
        writeText(active, `${loginImage}\n`);
        shell.sessionMode.emit('updated');
        check(!playback._child && !bg._content && bg._screens[0].get_first_child()?.style.includes(loginImage),
            'GDM image did not replace the video');
        writeText(active, `${loginVideo}\n`);
        shell.sessionMode.emit('updated');
        waitForFrame(bg);
        const finalPlayer = bg._player;

        shell.sessionMode.currentMode = 'user';
        shell.sessionMode.isGreeter = false;
        shell.sessionMode.emit('updated');
        check(!finalPlayer._child && !bg._player && !bg._layer && !bg._signals.length,
            'GDM background survived sign-in transition');
    } finally {
        bg.destroy();
        dialog.destroy();
        gdmGroup.destroy();
        stage.hide();
        stage.context.get_backend().set_input_method(null);
    }
}

const ctx = Meta.create_context('02 Lock Screen test');
ctx.set_plugin_gtype(GObject.registerClass(class TestPlugin extends Meta.Plugin {}));
ctx.configure(['test', '--headless', '--no-x11', '--virtual-monitor=1280x720']);
ctx.setup();
try {
    exercise(ctx.get_backend().get_stage());
} finally {
    // Dispatch cancelled pipe reads before disposing the test compositor.
    const context = GLib.MainContext.default();
    while (context.pending())
        context.iteration(false);
    // Release actor wrappers while Clutter still owns its context.
    imports.system.gc();
}
