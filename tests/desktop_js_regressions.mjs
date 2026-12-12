import { createContext, runInContext } from 'node:vm';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import * as Ecs from '../base/extensions/pop-shell@system76.com/ecs.js';
import * as NodeMod from '../base/extensions/pop-shell@system76.com/node.js';
import {
    exception_applies,
    literal_rule_field,
} from '../base/extensions/pop-shell@system76.com/float_pattern.js';
import { WobblyModel } from '../base/extensions/compiz-windows-effect@hermes83.github.com/src/effects/wobbly_model.js';
import {
    safe_speedup_divider,
    settings_for_effect,
    DEFAULT_SPEEDUP_FACTOR,
} from '../base/extensions/compiz-windows-effect@hermes83.github.com/settings_data.js';

import {
    SNAP_LAYOUTS,
    computeZoneRect,
    isInTopTrigger,
} from '../base/extensions/02-snap-layout@02os/layouts.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const pop = join(root, 'base/extensions/pop-shell@system76.com');
const compiz = join(root, 'base/extensions/compiz-windows-effect@hermes83.github.com');
const flourish = join(root, 'base/extensions/flourish@orsso.github.io');

function assertTilingControls() {
    // Evaluate the shipped classes without starting a Shell session. Share
    // the Pop Shell wrapper, but keep its private Ext instance module-local.
    const popSource = readFileSync(join(pop, 'extension.js'), 'utf8');
    const popClasses = popSource.slice(popSource.indexOf('export class Ext '),
        popSource.indexOf('const handler = windowAttentionHandler'))
        .replace('export class Ext', 'class Ext')
        .replace('export default class PopShellExtension', 'class PopShellExtension');
    const snapSource = readFileSync(join(dirname(pop), '02-snap-layout@02os/extension.js'), 'utf8')
        .replace(/^import .*;$/gm, '')
        .replace('export default class SnapLayoutExtension', 'class SnapLayoutExtension');
    const switchItem = {state: true, toggle() { this.state = !this.state; }};
    const Main = {
        panel: {statusArea: {'pop-shell': {menu: {_getMenuItems: () => [switchItem]}}}},
        notify() {},
    };
    const context = createContext({
        Ecs, Main, Tags: {Floating: 1, ForceTile: 3}, Extension: class {},
        Gio: {Settings: {sync() {}}},
    });
    const runtime = runInContext(popClasses + `
        ext = Object.create(Ext.prototype);
        globalThis.popShellExtension = new PopShellExtension();
        ext;`, context);
    const snap = runInContext(snapSource + '\nnew SnapLayoutExtension()', context);
    let mode = 'float-window';
    let enabled = true;
    snap._settings = {
        get_boolean: key => key === 'enabled' ? enabled : true,
        get_string: () => mode,
    };
    let floating = false;
    const target = {};
    const win = {entity: [1, 0], prev_rect: {}};
    runtime.get_window = meta => meta === target ? win : null;
    runtime.is_floating = () => floating;
    runtime.delete_tag = () => {};
    runtime.add_tag = (_entity, tag) => { floating = tag === 1; };
    let detaches = 0;
    runtime.auto_tiler = {
        detach_window(ext, entity) {
            assert.equal(ext, runtime);
            assert.equal(entity, win.entity);
            assert.equal(win.ignore_detach, true);
            detaches++;
        },
    };
    assert.equal(snap._applyTilingHandoff(target), true);
    assert.equal(snap._applyTilingHandoff(target), true);
    assert.equal(detaches, 1);
    assert.equal(win.prev_rect, null);
    assert.equal(win.ignore_detach, false);
    assert.equal(snap._applyTilingHandoff({}), false);
    assert.equal(switchItem.state, true, 'floating must preserve global tiling');
    mode = 'hide-while-tiling';
    assert.equal(snap._canSnap(), false);
    snap._togglePicker(); // Hidden pickers must not even query a focused window.
    mode = 'disable-tiling';
    assert.equal(snap._applyTilingHandoff(target), true);
    assert.equal(switchItem.state, false);
    enabled = false;
    snap._syncPanelButton();
    assert.ok(!snap._panelButton);

    const fork = {monitor: 0};
    runtime.settings = {gap_inner: () => 4, gap_outer: () => 4, smart_gaps: () => false};
    runtime.auto_tiler.forest = {toplevel: new Map([[0, [1]]]), forks: new Map([[1, fork]])};
    runtime.auto_tiler.tile = () => {};
    let updates = 0;
    runtime.auto_tiler.update_toplevel = (ext, node) => {
        assert.equal(node, fork);
        updates++;
    };
    for (const scale of [1, 2]) {
        runtime.dpi = scale;
        runtime.on_gap_inner();
        runtime.on_gap_outer();
        assert.equal(runtime.gap_inner, 4 * scale);
        assert.equal(runtime.gap_inner_half, 2 * scale);
        assert.equal(runtime.gap_outer, 4 * scale);
    }
    assert.equal(updates, 2);
}

function assertFloatLiterals() {
    const titles = ['Compile (', 'Compile [draft]', 'file.txt', 'a+b', 'C:\\Program Files\\App'];
    const impostors = {
        'Compile (': 'Compile X',
        'Compile [draft]': 'Compile d',
        'file.txt': 'fileXtxt',
        'a+b': 'aaab',
        'C:\\Program Files\\App': 'C:Program FilesApp',
    };
    for (const title of titles) {
        const stored = {
            class: literal_rule_field('org.gnome.Console'),
            title: literal_rule_field(title),
        };
        assert.equal(exception_applies([stored], 'org.gnome.Console', title), true, title);
        assert.equal(exception_applies([stored], 'org.gnome.Console', impostors[title]), false, title);
        assert.equal(exception_applies([stored], 'orgXgnomeXConsole', title), false, title);
    }

    assert.equal(
        exception_applies([{ class: 'org.gnome.Console', title: 'Compile (' }], 'org.gnome.Console', 'Compile ('),
        true,
    );
    assert.equal(
        exception_applies([{ class: 'ibus-.*' }], 'ibus-daemon', 'x'),
        true,
    );
    assert.equal(
        exception_applies([{ class: 'Steam', title: '^.*(Guard|Login).*' }], 'Steam', 'Steam Guard'),
        true,
    );

    for (const name of ['config.js', 'floating_exceptions/config.js']) {
        const source = readFileSync(join(pop, name), 'utf8');
        assert.match(source, /literal_rule_field\(wmclass/);
        assert.match(source, /literal_rule_field\(title\)/);
        assert.match(source, /exception_applies\(/);
        assert.doesNotMatch(source, /new RegExp\(rule\./);
    }
}

function assertEntities() {
    assert.equal(Ecs.entity_eq([1, 0], [1, 99]), false);
    assert.equal(Ecs.entity_eq([1, 99], [1, 99]), true);
    assert.equal(NodeMod.Node.window([1, 99]).is_window([1, 0]), false);
    assert.equal(NodeMod.stack_find({ entities: [[1, 99]] }, [1, 0]), null);
    assert.equal(NodeMod.stack_find({ entities: [[1, 99], [2, 0]] }, [2, 0]), 1);

    const world = new Ecs.World();
    const windows = world.register_storage();
    world.create_entity();
    const old = world.create_entity();
    windows.insert(old, 'old window');
    world.delete_entity(old);
    const replacement = world.create_entity();
    windows.insert(replacement, 'replacement window');
    assert.deepEqual(old, [1, 0]);
    assert.equal(windows.get(old), null);
    assert.deepEqual(replacement, [1, 1]);
    assert.equal(windows.get(replacement), 'replacement window');

    // Slot 0 reuse and double-delete safety
    const slotWorld = new Ecs.World();
    const slotWindows = slotWorld.register_storage();
    const slotOld = slotWorld.create_entity();
    slotWindows.insert(slotOld, 'zero');
    slotWorld.delete_entity(slotOld);
    const slotNext = slotWorld.create_entity();
    slotWindows.insert(slotNext, 'next');
    assert.deepEqual(slotOld, [0, 0]);
    assert.deepEqual(slotNext, [0, 1]);
    assert.equal(slotWindows.get(slotOld), null);
    assert.equal(slotWindows.get(slotNext), 'next');
    slotWorld.delete_entity(slotOld);
    assert.equal(slotWindows.get(slotNext), 'next');

    // Storage.insert bounds check: inserting past current length fills gaps with null
    const sparseStorage = slotWorld.register_storage();
    sparseStorage.insert([4, 0], 'sparse');
    assert.equal(sparseStorage.store.length, 5);
    for (let idx = 0; idx < 4; idx += 1) {
        assert.equal(sparseStorage.store[idx], null, `slot ${idx} should be null`);
    }
    assert.equal(sparseStorage.get([4, 0]), 'sparse');

    // World.unregister_storage handles index 0 and missing (-1) safely
    const regWorld = new Ecs.World();
    const firstStorage = regWorld.register_storage();
    const secondStorage = regWorld.register_storage();
    const orphanStorage = new Ecs.Storage();
    regWorld.unregister_storage(orphanStorage);
    assert.equal(regWorld.storages.length, 2);
    regWorld.unregister_storage(firstStorage);
    assert.equal(regWorld.storages.length, 1);
    assert.equal(regWorld.storages[0], secondStorage);
    regWorld.unregister_storage(secondStorage);
    assert.equal(regWorld.storages.length, 0);
}

async function assertLauncherService() {
    const raw = readFileSync(join(pop, 'launcher_service.js'), 'utf8');
    let timeoutCb = null;
    let readCb = null;
    const closedEvents = [];
    const source = raw
        .replace(/^import \* as log from '\.\/log\.js';$/m, 'const log = { error() {} };')
        .replace(/^import Gio from 'gi:\/\/Gio';$/m, 'const Gio = { IOErrorEnum: { CANCELLED: 1 } };')
        .replace(
            /^import GLib from 'gi:\/\/GLib';$/m,
            'const GLib = { PRIORITY_DEFAULT: 0, timeout_add(_p, _ms, cb) { globalThis.__launcherTimeoutCb = cb; return 1; } };',
        )
        .replace(/^const \{ byteArray \} = imports;$/m, 'const byteArray = { toString: (b) => String(b) };');

    const mod = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
    const mkStream = (name) => ({
        closes: 0,
        has_pending() { return false; },
        close() { this.closes += 1; },
        write_all() {},
        read_line_async(_p, _c, cb) { readCb = cb; },
        read_line_finish() { return [null]; },
        name,
    });
    const serviceObj = {
        stdin: mkStream('stdin'),
        stdout: mkStream('stdout'),
        cancellable: { cancel() {} },
    };
    const svc = new mod.LauncherService(serviceObj, () => {}, () => closedEvents.push('closed'));
    readCb(serviceObj.stdout, {});
    assert.equal(closedEvents.length, 1);
    svc.exit();
    timeoutCb = globalThis.__launcherTimeoutCb;
    assert.equal(typeof timeoutCb, 'function');
    assert.equal(timeoutCb(), false);
    assert.equal(serviceObj.stdin.closes, 1, 'stdin should be closed once');
    assert.equal(serviceObj.stdout.closes, 1, 'stdout should be closed once');
}

async function assertCompizFixes() {
    assert.equal(safe_speedup_divider(0), DEFAULT_SPEEDUP_FACTOR);
    assert.equal(safe_speedup_divider(-4), DEFAULT_SPEEDUP_FACTOR);
    assert.equal(safe_speedup_divider(Number.POSITIVE_INFINITY), DEFAULT_SPEEDUP_FACTOR);
    assert.equal(safe_speedup_divider(Number.NaN), DEFAULT_SPEEDUP_FACTOR);
    assert.equal(safe_speedup_divider(8), 8);

    const prepared = settings_for_effect({
        SPEEDUP_FACTOR: { key: 'speedup-factor-divider', get() { return 0; }, set() {} },
    });
    assert.equal(prepared.SPEEDUP_FACTOR.get(), DEFAULT_SPEEDUP_FACTOR);

    // mass=100 must clamp to >= 1 and springs array length must be 24
    const model = new WobblyModel({ sizeX: 200, sizeY: 120, friction: 3.5, springK: 3.8, mass: 100 });
    assert.equal(model.mass, 1);
    assert.equal(model.springs.length, 24);
    assert.ok(model.springs.every((s) => s && s.a && s.b));
    model.grab(10, 10);
    model.move(25, 15);
    model.step(16 / 0);
    model.step(Number.POSITIVE_INFINITY);
    model.step(Number.NaN);
    model.step(2);
    for (const obj of model.objects) {
        assert.ok(Number.isFinite(obj.x) && Number.isFinite(obj.y), 'object coords remain finite');
    }

    // wobbly.js: guard 0x0 actor without throwing or producing NaN
    const wobblyRaw = readFileSync(join(compiz, 'src/effects/wobbly.js'), 'utf8')
        .replace(/^import Clutter from 'gi:\/\/Clutter';$/m, 'const Clutter = { DeformEffect: class { _init() {} set_n_tiles() {} vfunc_set_actor() {} get_actor() { return null; } } };')
        .replace(/^import Cogl from 'gi:\/\/Cogl';$/m, 'const Cogl = { Color: class { init_from_4f() {} } };')
        .replace(/^import GObject from 'gi:\/\/GObject';$/m, 'const GObject = { registerClass() {} };')
        .replace(/^import \* as Main from 'resource:\/\/\/org\/gnome\/shell\/ui\/main\.js';$/m, 'const Main = { overview: { connect() { return 1; }, disconnect() {} } };')
        .replace(/from '\.\/wobbly_model\.js';/, `from '${pathToFileURL(join(compiz, 'src/effects/wobbly_model.js')).href}';`)
        .replace(/from '\.\.\/\.\.\/settings_data\.js';/, `from '${pathToFileURL(join(compiz, 'settings_data.js')).href}';`);

    const { WobblyEffect } = await import('data:text/javascript;base64,' + Buffer.from(wobblyRaw).toString('base64'));
    const effect = new WobblyEffect();
    effect._init({
        op: 'move',
        settingsData: {
            FRICTION: { get: () => 3.5 },
            SPRING_K: { get: () => 3.8 },
            SPEEDUP_FACTOR: { get: () => 12 },
            MASS: { get: () => 70 },
            X_TILES: { get: () => 6 },
            Y_TILES: { get: () => 6 },
        },
    });
    effect.vfunc_set_actor({ get_size: () => [0, 0] });
    assert.equal(effect.initialized, false, 'zero-size actor should not initialize');
    const vertex = { tx: 0.5, ty: 0.5, x: 10, y: 20 };
    effect.vfunc_deform_vertex(100, 100, vertex);
    assert.deepEqual(vertex, { tx: 0.5, ty: 0.5, x: 10, y: 20 });

    // resize.js: single-argument Math.exp and 0x0 guard
    const resizeSrc = readFileSync(join(compiz, 'src/effects/resize.js'), 'utf8');
    assert.doesNotMatch(resizeSrc, /Math\.exp\([^)]*,/);
    assert.match(resizeSrc, /w > 0 && h > 0/);

    // extension.js: reduced-motion gate
    const compizExtSrc = readFileSync(join(compiz, 'extension.js'), 'utf8');
    assert.match(compizExtSrc, /notify::reduced-motion/);
    assert.match(compizExtSrc, /St\.ReducedMotion\.REDUCE/);
}

async function assertFlourishFixes() {
    const motionPrefRaw = readFileSync(join(flourish, 'lib/runtime/motionPreference.js'), 'utf8')
        .replace("import St from 'gi://St';", 'const St = globalThis.__flourishSt;');
    const settings = { enable_animations: true, reduced_motion: 0 };
    globalThis.__flourishSt = { Settings: { get: () => settings }, ReducedMotion: { REDUCE: 1 } };
    const { motionEnabled } = await import('data:text/javascript;base64,' + Buffer.from(motionPrefRaw).toString('base64'));
    assert.equal(motionEnabled(), true);
    settings.reduced_motion = 1;
    assert.equal(motionEnabled(), false);
    settings.reduced_motion = 0;
    settings.enable_animations = false;
    assert.equal(motionEnabled(), false);

    const extSrc = readFileSync(join(flourish, 'extension.js'), 'utf8');
    assert.match(extSrc, /notify::reduced-motion/);

    const surfaceSrc = readFileSync(join(flourish, 'lib/runtime/motionSurface.js'), 'utf8');
    assert.match(surfaceSrc, /#disposed/);
    assert.match(surfaceSrc, /actor\.disconnectObject\(this\);\s*(?:\/\/[^\n]*\n\s*)*actor\[property\] = original;/);

    const decSrc = readFileSync(join(flourish, 'lib/runtime/iconDecorations.js'), 'utf8');
    assert.match(decSrc, /this\.#label\?\.visible/);
    assert.match(decSrc, /this\.#iconBox\?\.connectObject/);

    const decInline = decSrc.replace(/^import .*?;\n/gm, '');
    const decUrl = 'data:text/javascript;base64,' + Buffer.from(
        'const St = { Bin: class {}, Label: class {} };\n' + decInline,
    ).toString('base64');
    const { IconDecorations } = await import(decUrl);
    let disposed = false;
    const actor = new Proxy(
        { connectObject() {}, disconnectObject() {}, get_children: () => [] },
        {
            get(target, key) {
                assert.equal(disposed, false, 'actor accessed after label hide');
                return target[key];
            },
        },
    );
    let decorations;
    const label = {
        connectObject() {},
        disconnectObject() {},
        hide() {
            disposed = true;
            decorations.dispose();
            decorations.update();
        },
    };
    decorations = new IconDecorations({
        container: { label },
        bin: actor,
        icon: { icon: { get_parent: () => actor } },
        onChanged() {},
    });
    decorations.dispose();
    decorations.dispose();
}

function assertSnapLayouts() {
    assert.equal(SNAP_LAYOUTS.length, 6);
    const ids = SNAP_LAYOUTS.map(l => l.id);
    assert.deepEqual(ids, ['halves', 'wide-left', 'thirds', 'main-stack', 'quarters', 'center-focus']);

    const area = { x: 0, y: 32, width: 1920, height: 1048 };
    for (const layout of SNAP_LAYOUTS) {
        // Fractional zone areas sum cleanly to 1.0
        const totalFrac = layout.zones.reduce((acc, z) => acc + z.w * z.h, 0);
        assert.ok(Math.abs(totalFrac - 1.0) < 1e-6, `${layout.id} area sum ${totalFrac}`);

        // Zero-gap pixel areas tile the entire workArea with zero overlap
        let zeroGapPixels = 0;
        for (const z of layout.zones) {
            const r = computeZoneRect(area, z, 0);
            assert.ok(Number.isInteger(r.x) && Number.isInteger(r.y));
            assert.ok(Number.isInteger(r.width) && Number.isInteger(r.height));
            assert.ok(r.x >= area.x && r.y >= area.y);
            assert.ok(r.x + r.width <= area.x + area.width);
            assert.ok(r.y + r.height <= area.y + area.height);
            assert.ok(r.width > 0 && r.height > 0);
            zeroGapPixels += r.width * r.height;
        }
        assert.equal(zeroGapPixels, area.width * area.height, `${layout.id} zero-gap sum`);

        // Positive gap respects outer & inner gaps and never goes negative
        for (const gap of [6, 12, 24]) {
            for (const z of layout.zones) {
                const r = computeZoneRect(area, z, gap);
                assert.ok(r.width > 0 && r.height > 0, `${layout.id}/${z.id} gap=${gap}`);
                assert.ok(r.x >= area.x + gap);
                assert.ok(r.y >= area.y + gap);
                assert.ok(r.x + r.width <= area.x + area.width - gap);
                assert.ok(r.y + r.height <= area.y + area.height - gap);
            }
        }

        // Tiny / empty workArea never yields negative bounds
        for (const tiny of [
            { x: 10, y: 20, width: 0, height: 0 },
            { x: 10, y: 20, width: 4, height: 4 },
            { x: 0, y: 0, width: 15, height: 10 },
        ]) {
            for (const z of layout.zones) {
                const r = computeZoneRect(tiny, z, 24);
                assert.ok(r.width >= 0 && r.height >= 0, `negative size on tiny area for ${layout.id}`);
            }
        }
    }

    // Exact inner gap between adjacent halves
    const halves = SNAP_LAYOUTS[0].zones;
    const left = computeZoneRect({ x: 100, y: 40, width: 1000, height: 800 }, halves[0], 7);
    const right = computeZoneRect({ x: 100, y: 40, width: 1000, height: 800 }, halves[1], 7);
    assert.equal(left.x, 107);
    assert.equal(right.x - (left.x + left.width), 7);
    assert.equal(1100 - (right.x + right.width), 7);

    // Top-center trigger check (middle 60% width)
    const mon = { x: 0, y: 0, width: 1000, height: 800 };
    assert.equal(isInTopTrigger(500, 40, mon, 32, 44), true);
    assert.equal(isInTopTrigger(199, 10, mon, 32, 44), false);
    assert.equal(isInTopTrigger(801, 10, mon, 32, 44), false);
    assert.equal(isInTopTrigger(500, 77, mon, 32, 44), false);
    assert.equal(isInTopTrigger(500, 44, mon, 0, 44), true);
}

async function assert02OsStatusExtensions() {
    const extBase = join(root, '..', '02_OS', 'profile/airootfs/usr/share/gnome-shell/extensions');
    const agentPath = join(extBase, '02-agent-status@02os', 'extension.js');
    const indexPath = join(extBase, '02-index-phase@02os', 'extension.js');
    if (!existsSync(agentPath) || !existsSync(indexPath))
        return;

    const stripShellImports = (src) => src
        .replace(/^import .*? from '(?:gi:\/\/|resource:\/\/\/).*?';\n/gm, '')
        .replace(/^/, [
            'const Clutter = { Orientation: { VERTICAL: 1 }, ActorAlign: { CENTER: 2 } };',
            'const GLib = { get_real_time: () => 1234567890, PRIORITY_DEFAULT: 0, SOURCE_CONTINUE: true };',
            'const Gio = {};',
            'const St = {};',
            'const Main = {};',
            'const PanelMenu = {};',
            'const PopupMenu = {};',
            'class Extension {}',
            '',
        ].join('\n'));

    const agentSrc = stripShellImports(readFileSync(agentPath, 'utf8'));
    const agentMod = await import('data:text/javascript;base64,' + Buffer.from(agentSrc).toString('base64'));

    const hashA = 'a'.repeat(64);
    const sample = {
        index_phase: 'indexing',
        watched_count: 3,
        approvals: [
            { id: '1', command_id: 'cmd-1', repo_path: '/tmp/repo', args_hash: hashA, decision: 'pending' },
            { id: '2', command_id: 'cmd-2', repo_path: '/tmp/repo', args_hash: 'b'.repeat(64), decision: 'allow' },
        ],
    };
    assert.equal(agentMod.pendingApprovalCount(sample.approvals), 1);
    assert.equal(agentMod.matchingApproval(sample.approvals, hashA.toUpperCase())?.id, '1');
    assert.equal(agentMod.matchingApproval(sample.approvals, 'short'), null);
    const payload = agentMod.buildDecidePayload(sample.approvals[0], 'allow', hashA);
    assert.equal(payload.method, 'daemon/decide');
    assert.equal(payload.params.confirmed_hash, hashA);

    const compactPending = agentMod.formatStatusIndicator(sample, true);
    assert.equal(compactPending.compact, true);
    assert.equal(compactPending.label, '02');
    assert.equal(compactPending.dotClass, 'o2-phase-indexing');
    assert.equal(compactPending.dotColor, '#38bdf8');
    assert.equal(compactPending.showPending, true);
    assert.equal(compactPending.pendingText, '1');

    const compactIdle = agentMod.formatStatusIndicator({ index_phase: 'complete', watched_count: 2, approvals: [] }, true);
    assert.equal(compactIdle.dotClass, 'o2-phase-complete');
    assert.equal(compactIdle.dotColor, '#34d399');
    assert.equal(compactIdle.showPending, false);
    assert.equal(compactIdle.pendingText, '');

    const compactStale = agentMod.formatStatusIndicator({ index_phase: 'stale', watched_count: 1, approvals: [] }, true);
    assert.equal(compactStale.dotClass, 'o2-phase-stale');
    assert.equal(compactStale.dotColor, '#fbbf24');

    const compactUnknown = agentMod.formatStatusIndicator({ index_phase: 'weird', watched_count: 0, approvals: [] }, true);
    assert.equal(compactUnknown.dotClass, 'o2-phase-idle');
    assert.equal(compactUnknown.dotColor, '#94a3b8');

    const verbose = agentMod.formatStatusIndicator(sample, false);
    assert.equal(verbose.compact, false);
    assert.equal(verbose.label, '02 agent: indexing · 3 repos · 2 approvals · [1 pending]');

    const verboseClean = agentMod.formatStatusIndicator({ index_phase: 'idle', watched_count: 0, approvals: [] }, false);
    assert.equal(verboseClean.label, '02 agent: idle · 0 repos · 0 approvals');

    const indexSrc = stripShellImports(readFileSync(indexPath, 'utf8'));
    const indexMod = await import('data:text/javascript;base64,' + Buffer.from(indexSrc).toString('base64'));
    assert.equal(indexMod.phaseFromText('indexing\n'), 'indexing');
    assert.equal(indexMod.phaseFromText('complete'), 'complete');
    assert.equal(indexMod.phaseFromText('stale'), 'stale');
    assert.equal(indexMod.phaseFromText('unknown-phase'), 'idle');
    assert.equal(indexMod.phaseFromText(null), 'idle');
}

function assertNewShellExtensionGuards() {
    const themeSrc = readFileSync(join(root, 'base/extensions/02-shell-theme@02os/extension.js'), 'utf8');
    assert.match(themeSrc, /mkdir_with_parents/);
    assert.match(themeSrc, /monitor_file/);
    assert.match(themeSrc, /monitor_directory/);
    assert.match(themeSrc, /02os-appearance\.css/);
    assert.match(themeSrc, /_expandLocalImports/);
    assert.match(themeSrc, /new St\.Theme\(/);
    assert.match(themeSrc, /o2os-light/);
    assert.match(themeSrc, /o2os-bar-frosted/);

    const layoutSrc = readFileSync(join(root, 'base/extensions/02-panel-layout@02os/extension.js'), 'utf8');
    assert.match(layoutSrc, /xyz\.o2os\.DesktopControl/);
    assert.match(layoutSrc, /SetAutoTiling/);
    assert.match(layoutSrc, /GetAutoTiling/);
    assert.match(layoutSrc, /ReloadShellTheme/);
    assert.match(layoutSrc, /unified-bottom/);
    assert.match(layoutSrc, /dashtodockContainer/);
    assert.match(layoutSrc, /St\.Side\.BOTTOM/);

    const snapSrc = readFileSync(join(root, 'base/extensions/02-snap-layout@02os/extension.js'), 'utf8');
    assert.match(snapSrc, /grab-op-begin/);
    assert.match(snapSrc, /grab-op-end/);
    assert.match(snapSrc, /open-snap-picker/);
    assert.match(snapSrc, /tiling-handoff/);
    assert.match(snapSrc, /removeKeybinding/);
}

assertTilingControls();
assertFloatLiterals();
assertEntities();
await assertLauncherService();
await assertCompizFixes();
await assertFlourishFixes();
assertSnapLayouts();
await assert02OsStatusExtensions();
assertNewShellExtensionGuards();

// Pop Shell launcher feedback row & panel indicator guards
const launcherSrc = readFileSync(join(pop, 'launcher.js'), 'utf8');
assert.match(launcherSrc, /append_search_option\(button,\s*\{\s*feedback:\s*true\s*\}\)/);
assert.match(launcherSrc, /this\.complete\s*=\s*\(\)\s*=>\s*\{[\s\S]*?!option\.result\.feedback/);
assert.match(launcherSrc, /this\.quit\s*=\s*\(id\)\s*=>\s*\{[\s\S]*?!option\.result\.feedback/);
assert.match(launcherSrc, /this\.copy\s*=\s*\(id\)\s*=>\s*\{[\s\S]*?option\.result\.feedback/);
const searchSrc = readFileSync(join(pop, 'search.js'), 'utf8');
assert.match(searchSrc, /Super\+A opens the app grid/);
assert.match(searchSrc, /if\s*\(feedback\)\s*\{[\s\S]*?shortcut\.hide\(\)/);
const panelSrc = readFileSync(join(pop, 'panel_settings.js'), 'utf8');
assert.match(panelSrc, /Window Tiling: Off/);
assert.doesNotMatch(panelSrc, /support\.system76\.com/);

console.log('appearance js regressions ok');
