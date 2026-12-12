// Real Mutter, St, Clutter, Gio.Settings and GStreamer with a test dialog.
// Do not start a GNOME login session or attach to a running user's desktop.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import St from 'gi://St';

import {LockBackground} from '../base/extensions/02-lock-screen@02os/background.js';

const Signals = GObject.registerClass({
    Signals: {'updated': {}, 'monitors-changed': {}},
}, class Signals extends GObject.Object {});

function check(value, description) {
    if (!value)
        throw new Error(description);
}

function waitForFrame(background) {
    const loop = new GLib.MainLoop(null, false);
    const deadline = GLib.get_monotonic_time() + 4 * GLib.USEC_PER_SEC;
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 25, () => {
        if (!background._content && GLib.get_monotonic_time() < deadline)
            return GLib.SOURCE_CONTINUE;
        loop.quit();
        return GLib.SOURCE_REMOVE;
    });
    loop.run();
    check(background._content instanceof St.ImageContent, 'No frame on the virtual monitor');
}

function exercise(stage) {
    const settings = new Gio.Settings({schema_id: 'org.gnome.shell.extensions.o2os-lock-screen'});
    check(settings.get_string('media') === '', 'Fresh settings must be solid black');
    const dialog = new St.Widget({width: 1280, height: 720});
    stage.add_child(dialog);
    dialog._backgroundGroup = new Clutter.Actor();
    dialog.add_child(dialog._backgroundGroup);
    const controls = new Clutter.Actor({reactive: true});
    dialog.add_child(controls);
    stage.show();

    const shell = {
        sessionMode: new Signals(),
        screenShield: {_dialog: dialog},
        layoutManager: new Signals(),
    };
    shell.layoutManager.monitors = [{x: 0, y: 0, width: 1280, height: 720}];
    const bg = new LockBackground(shell, stage, settings);
    try {
        check(!bg._layer, 'Desktop was modified');
        shell.sessionMode.currentMode = 'unlock-dialog';
        shell.sessionMode.isGreeter = true;
        shell.sessionMode.emit('updated');
        check(!bg._layer, 'Sign-in screen was modified');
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
    } finally {
        bg.destroy();
        dialog.destroy();
        stage.hide();
    }
}

const ctx = Meta.create_context('02 Lock Screen test');
ctx.set_plugin_gtype(GObject.registerClass(class TestPlugin extends Meta.Plugin {}));
ctx.configure(['test', '--headless', '--no-x11', '--virtual-monitor=1280x720']);
ctx.setup();
try {
    exercise(ctx.get_backend().get_stage());
} finally {
    // Release actor wrappers while Clutter still owns its context.
    imports.system.gc();
}
