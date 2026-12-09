"""Video captions keep unclear speech (marked), mic commands stay strict."""
from workbench import voice


class Seg:
    def __init__(self, start, end, text, nsp, lp):
        self.start, self.end, self.text, self.no_speech_prob, self.avg_logprob = start, end, text, nsp, lp


class Info:
    language, language_probability = "en", 0.99


class Model:
    def transcribe(self, *a, **k):
        return iter([Seg(0, 1, "push B now", 0.1, -0.3), Seg(1, 2, "rotate rotate", 0.4, -1.6),
                     Seg(2, 3, "thanks for watching", 0.2, -0.3), Seg(3, 4, "zzz", 0.95, -1.9)]), Info()


def test_keep_unclear_for_captions_strict_for_commands(cfg, monkeypatch):
    monkeypatch.setattr(voice, "_load", lambda c: Model())
    strict = voice.transcribe_full(cfg, "x.wav", language="en")
    assert [s["text"] for s in strict["segments"]] == ["push B now"]
    caps = voice.transcribe_full(cfg, "x.wav", language="en", keep_unclear=True)
    assert [s["text"] for s in caps["segments"]] == ["push B now", "rotate rotate (?)"]      # unclear kept + marked; hallucination/noise dropped


def test_wrong_language_is_redone_in_the_users_languages(cfg, monkeypatch):
    calls = []

    class Danish:
        language, language_probability = "da", 0.41
        all_language_probs = [("da", 0.41), ("ur", 0.30), ("hi", 0.20), ("en", 0.05)]

    class Urdu:
        language, language_probability = "ur", 0.9

    class M:
        def transcribe(self, path, language=None, **k):
            calls.append(language)
            if language is None:
                return iter([Seg(0, 1, "Nej, men jeg gærer om", 0.1, -0.3)]), Danish()
            return iter([Seg(0, 1, "نئی پلے لسٹ چلاؤ", 0.1, -0.3)]), Urdu()
    monkeypatch.setattr(voice, "_load", lambda c: M())
    cfg.voice.language = None
    r = voice.transcribe_full(cfg, "x.wav")
    assert calls == [None, "ur"] and r["language"] == "ur" and "پلے" in r["text"]
