import GLib from 'gi://GLib';

import {LockVideo} from '../base/extensions/02-lock-screen@02os/player.js';

function play(path, expectedError) {
    const loop = new GLib.MainLoop(null, false);
    let count = 0;
    let failure = null;
    const player = new LockVideo(path, (data, w, h) => {
        if (data.length !== 4 * w * h || w !== 160 || h !== 90)
            throw new Error('Bad decoded frame');
        if (++count === 18) // The half-second fixture contains only 12 frames.
            loop.quit();
    }, error => {
        failure = error;
        loop.quit();
    });
    const timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 4000, () => {
        failure = new Error('Playback timed out');
        loop.quit();
        return GLib.SOURCE_CONTINUE;
    });
    loop.run();
    GLib.source_remove(timer);
    player.stop();
    if (failure?.message !== expectedError || (expectedError && count > 0))
        throw failure ?? new Error('Expected playback failure');
    if (player._pipeline || player._timer)
        throw new Error('Video resources still live');
}

play(ARGV[0]);
play(ARGV[1], 'Cannot decode lock screen clip');
play(ARGV[2], 'Invalid clip duration');
