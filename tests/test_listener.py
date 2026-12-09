import array, math
from workbench.listener import Segmenter, rms_int16, write_wav


def blk(amp, n=1600):
    return array.array("h", [int(amp * math.sin(i * 0.3)) for i in range(n)]).tobytes()


def run(seq, muted=lambda: False):
    got = []
    s = Segmenter(got.append, muted=muted)
    for amp, count in seq:
        for _ in range(count):
            s.feed(blk(amp))
    return got


def test_utterance_after_pause():
    got = run([(50, 20), (9000, 15), (50, 20)])
    assert len(got) == 1 and len(got[0]) > 1600 * 2 * 15       # includes the speech
    assert len(got[0]) > 1600 * 2 * 15 + 1600 * 2 * 3          # plus lead-in


def test_two_utterances_and_cough_ignored():
    got = run([(50, 10), (9000, 10), (50, 20), (9000, 2), (50, 20), (9000, 8), (50, 20)])
    assert len(got) == 2                                        # the 0.2 s blip is dropped


def test_muted_discards_and_wav(tmp_path):
    assert run([(9000, 30), (50, 20)], muted=lambda: True) == []
    p = write_wav(tmp_path / "a.wav", blk(1000)); assert p.stat().st_size > 3000
    assert rms_int16(blk(0)) == 0
