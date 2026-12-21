"""Compare the browser filter to v4.1 on identical 48 kHz stereo frames."""
from pathlib import Path
import json
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from streamfix_player.decoder import decode
from streamfix_player.engine import CycleProcessor

RUN = """
import fs from 'node:fs';
import {Filter} from './web/filter.js';
const b = fs.readFileSync(0);
const pcm = new Float32Array(b.buffer, b.byteOffset, b.byteLength / 4);
const processor = new Filter();
for (let i = 0; i < pcm.length; i += 2304) {
    const out = processor.push(pcm.subarray(i, i + 2304));
    process.stdout.write(Buffer.from(out.buffer));
}
process.stdout.write(Buffer.from(processor.finish().buffer));
console.error(JSON.stringify([processor.gaps,processor.repeats,processor.joins]));
"""


def compare(name, pcm):
    player = CycleProcessor()
    expected = np.concatenate([
        player.push(pcm[i:i+1152]) for i in range(0, len(pcm), 1152)
    ] + [player.finish()])
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUN], cwd=ROOT, check=True,
        input=pcm.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    actual = np.frombuffer(result.stdout, dtype=np.float32).reshape(-1, 2)
    np.testing.assert_equal(actual.shape, pcm.shape)
    counts = [player.sp.n_gap, player.sp.n_repeat, player.sp.n_join]
    np.testing.assert_equal(json.loads(result.stderr), counts)
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-6)
    print(name, len(actual), "samples/channel,", player.sp.n_gap, "gaps,",
          player.sp.n_repeat, "repeats,", player.sp.n_join, "joins, max error", np.max(abs(actual-expected)))
    return player.sp


if __name__ == "__main__":
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.02, (96000, 2)).astype(np.float32)
    assert not compare("noise", noise).n_gap
    t = np.arange(48000 * 6) / 48000
    tone = np.stack([np.sin(2*np.pi*f*t + 12*t*t) for f in (193, 214)], axis=1)
    # Every eighth boundary repeats 448 samples. The others skip 64.
    blocks = [tone[i*1024 - (i//8)*512:][:960] for i in range(280)]
    x = np.concatenate(blocks).astype(np.float32) * 0.2
    x[96000:115200] = 0
    edits = compare("damaged", x)
    assert edits.n_gap and edits.n_repeat
    for filename in sys.argv[1:]:
        compare(filename, np.concatenate(list(decode(filename))))
