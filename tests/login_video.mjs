// Run without a display, a session bus or a working GStreamer plugin scanner.
import GLib from 'gi://GLib';
import {LoginVideo} from '../base/extensions/02-lock-screen@02os/loginVideo.js';

const [normal, exact, over, short, corrupt] = ARGV;
function check(ok, message) {
    if (!ok)
        throw new Error(message);
}

function play(path, expectedFrames, expectedFailure, Player = LoginVideo) {
    const loop = new GLib.MainLoop(null, false);
    let frames = 0;
    let failure = null;
    const start = GLib.get_monotonic_time();
    let previous = start;
    let longestGap = 0;
    const heartbeat = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 20, () => {
        const now = GLib.get_monotonic_time();
        longestGap = Math.max(longestGap, now - previous);
        previous = now;
        if (now - start > 8 * GLib.USEC_PER_SEC) {
            failure = new Error('No response from player');
            loop.quit();
        }
        return GLib.SOURCE_CONTINUE;
    });
    const player = new Player(path, (data, width, height) => {
        check(width === (path === normal ? 256 : 160) && height === (path === normal ? 144 : 90),
            'Unexpected dimensions');
        check(data.length === width * height * 4, 'Partial frame escaped the reader');
        if (++frames === expectedFrames && !expectedFailure)
            loop.quit();
    }, error => {
        failure = error;
        loop.quit();
    });
    try {
        loop.run();
    } finally {
        GLib.source_remove(heartbeat);
        player.stop();
    }
    longestGap = Math.max(longestGap, GLib.get_monotonic_time() - previous);
    check(!player._deadline && !player._child && !player._onFrame, 'Player still owns resources');
    check(frames === expectedFrames && (expectedFailure ? expectedFailure.test(failure?.message) : !failure),
        `${Player.name} produced ${frames} frames, error ${failure?.message}`);
    check(longestGap < 500000, `Main loop paused for ${longestGap / 1000} ms`);
    print(`${Player.name}: ${frames} frames, longest timer gap ${(longestGap / 1000).toFixed(1)} ms`);
}

class SlowProbe extends LoginVideo {
    _spawn() {
        return super._spawn(['/usr/bin/sleep', '15']);
    }
}

class BrokenDecoder extends LoginVideo {
    _spawn(argv) {
        return super._spawn(argv[0].endsWith('ffmpeg') ? ['/usr/bin/false'] : argv);
    }
}

class MissingDecoder extends LoginVideo {
    _spawn(argv) {
        return super._spawn(argv[0].endsWith('ffmpeg') ? ['/no/such/ffmpeg'] : argv);
    }
}

class StalledDecoder extends LoginVideo {
    _spawn(argv) {
        if (argv[0].endsWith('ffprobe'))
            return super._spawn(argv);
        // One frame and a partial next frame. Only complete frames count.
        return super._spawn(['/usr/bin/python3', '-I', '-c',
            'import sys,time; sys.stdout.buffer.write(bytes(256*144*4+1)); sys.stdout.flush(); time.sleep(15)']);
    }
}

play(normal, 3);
play(exact, 3);
play(short, 30); // Two whole repeats of a 12-frame fixture, then six more frames.
play(over, 0, /Invalid login video/);
play(corrupt, 0, /Cannot probe/);
play(normal, 0, /decoder stopped/, BrokenDecoder);
play(normal, 0, /ffmpeg/, MissingDecoder);
play(normal, 0, /timed out/, SlowProbe);
play(normal, 1, /timed out/, StalledDecoder);
