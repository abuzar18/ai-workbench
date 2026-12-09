"""make_montage: every action moment in order, dead time cut (real complaint: 2 kills + the post-round screen from a 5-min clip)."""
import json
import httpx
from workbench import cloud, video_brain
from workbench.tools.montage import plan, graph

EV = [{"start": 10, "end": 14, "kills": 1, "kill_times": [13], "label": "1k", "hype": 6},
      {"start": 15, "end": 19, "kills": 2, "kill_times": [17, 18.5], "label": "2k", "hype": 8},
      {"start": 60, "end": 63, "kills": 0, "kill_times": [], "label": "fight", "hype": 3},
      {"start": 120, "end": 130, "kills": 3, "kill_times": [124, 126, 129], "label": "3k clutch", "hype": 10}]
DEAD = [{"start": 19.2, "end": 30, "what": "round end"}, {"start": 0, "end": 9, "what": "buy phase"}]


def test_plan_keeps_all_action_in_order_and_cuts_the_round_end():
    segs = plan(EV, DEAD, 300, 100)
    assert [s["label"] for s in segs] == ["1k + 2k", "fight", "3k clutch"]          # close fights merged, order kept
    assert segs[0]["end"] <= 19.6 and segs[0]["kill_times"] == [13, 17, 18.5]       # stops right after the kill, not on the banner
    assert all(s["start"] >= 0 and s["end"] <= 300 for s in segs)


def test_plan_fits_the_target_by_dropping_the_weakest():
    assert [s["label"] for s in plan(EV, DEAD, 300, 22)] == ["1k + 2k", "3k clutch"]   # 'fight' (no kills) goes first
    one = plan(EV, DEAD, 300, 6)
    assert len(one) == 1 and one[0]["label"] == "3k clutch" and abs((one[0]["end"] - one[0]["start"]) - 6) < 0.01
    assert 124 - 0.01 <= one[0]["start"] + 0.5 and one[0]["end"] >= 126                # trimmed AROUND the kills


def test_graph_is_one_pass_with_flash_and_kill_punch():
    segs = plan(EV, DEAD, 300, 100)
    g = graph(segs, 1920, 1080, False, True, 30.0, "edits/t.title.txt", "", True)
    assert "split=3" in g and "asplit=3" in g and "concat=n=3:v=1:a=1" in g and "loudnorm" in g
    assert "trim=start=119.600" in g and "exp(-pow((t-4.40)*4,2))" in g               # kill at 124 s = 4.4 s into the piece
    assert "[outv]" in g and "[outa]" in g and "drawtext" in g
    assert "asplit" not in graph(segs[:1], 1080, 1920, True, False, 10.0)              # no audio track -> video only


def test_gemini_video_analysis_upload_ask_clean_and_delete(cfg, tmp_path, monkeypatch):
    cloud.save(cfg, provider="gemini", key="AQ.k", model="gemini-flash-latest")
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x" * 100)
    monkeypatch.setattr(video_brain, "make_proxy", lambda s, o: src)
    calls = []
    answer = {"game": "Valorant", "events": [{"start": 50, "end": 58, "kills": 2, "kill_times": [54, 56], "label": "2k", "hype": 8},
                                             {"start": 5, "end": 5.2, "kills": 0, "label": "too short"},
                                             {"start": 280, "end": 999, "kills": 1, "kill_times": [290], "label": "late", "hype": 6}],
              "dead": [{"start": 0, "end": 20, "what": "buy phase"}], "summary": "ok"}
    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        if req.url.path == "/upload/v1beta/files":
            return httpx.Response(200, headers={"x-goog-upload-url": "https://generativelanguage.googleapis.com/up/1"})
        if req.url.path == "/up/1":
            return httpx.Response(200, json={"file": {"name": "files/abc", "uri": "https://x/files/abc", "state": "ACTIVE", "mimeType": "video/mp4"}})
        if ":generateContent" in req.url.path:
            if "gemini-4" in req.url.path or "gemini-3." in req.url.path:
                return httpx.Response(429, text="quota")                               # strong models over the free quota
            if "gemini-flash-latest" in req.url.path:
                return httpx.Response(503, text="busy")                                 # busy (retried, then next model)
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]})
        return httpx.Response(200, json={})
    monkeypatch.setattr(video_brain.time, "sleep", lambda s: None)
    monkeypatch.setattr(video_brain, "_SKIP", {})
    out = video_brain.analyse(cfg, src, tmp_path / "work", 300.0, "Valorant", client=httpx.Client(transport=httpx.MockTransport(handler)))
    gen = [p for _, p in calls if ":generateContent" in p]
    assert gen[0].endswith("gemini-4-carbon:generateContent") and sum("gemini-flash-latest:" in p for p in gen) == 3   # strongest first; busy retried ONCE, then skipped by the other windows
    assert sum("gemini-4-carbon:" in p for p in gen) == 1 and sum(":generateContent" in p and "lite" in p for p in gen) == 6   # 5 windows + 1 full pass
    assert out["model"] == "gemini-flash-lite-latest" and len(out["events"]) == 2 and out["events"][1]["end"] == 300.0
    assert ("DELETE", "/v1beta/files/abc") in calls                                      # the user's video is not left on Google
    again = video_brain.analyse(cfg, src, tmp_path / "work", 300.0, client=httpx.Client(transport=httpx.MockTransport(lambda r: 1 / 0)))
    assert again["events"] == out["events"]                                              # cached: no second upload


def test_no_gemini_key_means_local_fallback(cfg, tmp_path):
    assert video_brain.analyse(cfg, tmp_path / "v.mp4", tmp_path / "w", 10.0) is None


def test_cloud_raises_the_parallel_limits(cfg):
    assert cloud.slots(cfg) == cfg.jobs.parallel and cloud.slots(cfg, "team") == cfg.team.parallel
    cloud.save(cfg, provider="gemini", key="AQ.k")
    assert cloud.slots(cfg) == cfg.jobs.cloud_parallel and cloud.slots(cfg, "team") == cfg.team.cloud_parallel
    cloud.save(cfg, use_for="big")
    assert cloud.slots(cfg) == cfg.jobs.parallel                                         # local still does the quick tasks


def test_screen_text_check_cuts_buy_phase_frames():
    from workbench.tools.montage import alive_runs, DEAD_TEXT
    assert alive_runs([True, True, False, False, False, True, False], 0.5, 100.0) == [(101.0, 102.5), (103.0, 103.5)]
    assert alive_runs([False] * 4, 0.5, 10.0) == [(10.0, 12.0)] and alive_runs([True] * 3, 0.5, 0.0) == []
    for t in ("BUY PHASE", "ROUND WIN", "SPECTATING Gekko", "VICTORY", "Press B to buy"):
        assert DEAD_TEXT.search(t)
    for t in ("Vandal", "HEADSHOT", "100", "A SITE", "CLUTCH"):
        assert not DEAD_TEXT.search(t)


def test_windows_shift_and_merge():
    from workbench.video_brain import windows, to_absolute, merge
    ws = windows(300)
    assert ws[0] == (0.0, 75.0) and ws[-1][1] == 300 and all(b - a <= 75 for a, b in ws)
    assert all(ws[i][1] > ws[i + 1][0] for i in range(len(ws) - 1))                # overlapping: no fight falls in a gap
    rel = {"events": [{"start": 5, "end": 12, "kill_times": [10]}], "dead": [{"start": 0, "end": 4}]}
    ab = to_absolute(rel, 134.0, 209.0)                                               # model answered in seconds of the part
    assert ab["events"][0]["start"] == 139 and ab["events"][0]["kill_times"] == [144] and ab["dead"][0]["end"] == 138
    keep = {"events": [{"start": 140, "end": 150, "kill_times": [145]}], "dead": []}
    assert to_absolute(keep, 134.0, 209.0)["events"][0]["start"] == 140                # already absolute: untouched
    e = lambda a, b, k, h=5: {"start": a, "end": b, "kills": len(k), "kill_times": k, "label": f"{a}", "hype": h}
    m = merge([{"events": [e(60, 72, [70])], "dead": [], "game": "Valorant"}, {"events": [e(68, 76, [70.4, 74], 8)], "dead": []}])
    assert len(m["events"]) == 1 and m["events"][0]["kill_times"] == [70, 74] and m["events"][0]["hype"] == 8 and m["game"] == "Valorant"


def test_publish_chapters_and_story_timing_and_run_python(cfg):
    from workbench.tools.publish import chapters
    from workbench.tools.story import scene_times, slug
    m = [{"at": a, "label": l, "hype": 5} for a, l in [(0, "1k"), (7, "2k"), (23, "1k"), (30, "1k"), (42, "2k"), (56, "2k"), (63, "2k")]]
    ch = chapters(m, 78)
    assert ch[0][0] == 0 and len(ch) >= 3 and all(ch[i + 1][0] - ch[i][0] >= 10 for i in range(len(ch) - 1))
    assert chapters(m[:2], 15) == []                                                    # YouTube needs 3+ chapters of 10 s
    assert scene_times([{"narration": "a " * 23}, {"narration": "hi"}]) == [(0.0, 10.8), (10.8, 3.0)]
    assert slug("Raat Baaki!") == "raat_baaki"
    from workbench.tools import REGISTRY, Ctx
    out = REGISTRY["run_python"].fn(Ctx(cfg, None), "import pathlib; pathlib.Path('exports').mkdir(exist_ok=True); "
                                                     "pathlib.Path('exports/x.txt').write_text('hi'); print(6*7)")
    assert "ok" in out and "42" in out and "exports/x.txt" in out


def test_tool_arguments_are_fitted_not_failed(cfg):
    from workbench.tools.base import fit_args, REGISTRY
    f = REGISTRY["look_at_screen"].fn
    assert fit_args(f, {"region": "top", "monitor": 2})["question"]                     # missing question -> full description
    assert "region" not in fit_args(f, {"region": "top", "question": "q"})


def test_cinematic_prompts_and_camera_moves():
    from workbench import cinema
    ch = [{"name": "Ali", "look": "19, round glasses, red hoodie"}]
    p = cinema.shot_prompt({"shot": "close", "angle": "low", "characters": ["Ali"], "action": "Ali stares at a dead PC",
                            "mood": "tense"}, ch, "animated")
    assert p.startswith("3D animated movie still") and "close-up on the face, low angle" in p    # style FIRST for drawn looks
    assert "round glasses, red hoodie" in p and "no text" in p
    assert cinema.shot_prompt({"shot": "wide"}, ch, "realistic").startswith("wide shot")
    assert "photorealistic" in cinema.shot_prompt({"mood": "sad"}, ch, "realistic")
    assert "on/89" in cinema.move_filter("pan_left", 90, 1080, 1920) and "1.0+0.0012*on" in cinema.move_filter("push_in", 60, 10, 10)
    assert cinema.pick_look("bachon ke liye jadu ki kahani") == "animated" and cinema.pick_look("crime drama") == "realistic"
    assert cinema.pick_look("anime fight") == "anime"


def test_pollinations_waits_out_the_free_limit(cfg, tmp_path, monkeypatch):
    import httpx
    from workbench import imagegen
    replies = [httpx.Response(402, text="Free limit reached: 1 image every 45 seconds per IP. Retry after 3s"),
               httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"})]
    waits = []
    monkeypatch.setattr(imagegen.time, "sleep", lambda s: waits.append(s))
    out = imagegen.pollinations_image(cfg, "a cat", tmp_path / "c.jpg", 768, 1344, seed=7,
                                      client=httpx.Client(transport=httpx.MockTransport(lambda r: replies.pop(0))))
    assert out and out.read_bytes().startswith(b"\xff\xd8") and waits == [5.0]


def test_broken_skill_yaml_is_still_read(tmp_path):
    from workbench import skillpacks
    md = tmp_path / "SKILL.md"
    md.write_text("---\nname: cine\ndescription: Use when: writing prompts: camera, light\n---\n# body", encoding="utf-8")
    p = skillpacks.parse(md)
    assert p and p["name"] == "cine" and p["description"].startswith("Use when")


def test_chat_sessions_are_isolated(cfg):
    from workbench import jobs, sessions
    a = jobs.submit_done(cfg, "valorant clip edit karo", "montage done")
    first = sessions.current(cfg)
    s2 = sessions.new(cfg)
    b = jobs.submit_done(cfg, "biryani ki recipe batao", "recipe ...")
    assert jobs.read_job(cfg, a)["session"] == first and jobs.read_job(cfg, b)["session"] == s2
    assert [t for t, _ in jobs.recent_turns(cfg)] == ["biryani ki recipe batao"]           # the cooking chat sees only itself
    sessions.switch(cfg, first)
    assert [t for t, _ in jobs.recent_turns(cfg)] == ["valorant clip edit karo"]
    titles = {r["id"]: r["title"] for r in sessions.list_sessions(cfg)}
    assert titles[s2].startswith("biryani ki recipe")                                       # named after its first message
    sessions.delete(cfg, s2)
    assert s2 not in {r["id"] for r in sessions.list_sessions(cfg)} and sessions.current(cfg) == first


def test_story_parts_queue_the_next_one(cfg, monkeypatch):
    from workbench.tools import story
    from workbench.tools.base import Ctx
    from workbench import jobs
    sent = []
    monkeypatch.setattr(jobs, "submit", lambda cfg, task, **k: sent.append((task, k)) or "J1")
    ctx = Ctx(cfg, None)
    msg = story.queue_next(ctx, {"title": "Raat Baaki", "parts": [{"part": 1}], "planned": 3})
    assert "Part 2 of 3" in msg and sent[0][0].startswith("make_story(series='raat_baaki')") and sent[0][1]["agent"] == "shorts_editor"
    assert story.queue_next(ctx, {"title": "x", "parts": [1, 2, 3], "planned": 3}).startswith("All 3 parts done")
    assert story.queue_next(ctx, {"title": "x", "parts": [1], "planned": 1}) == "" and len(sent) == 1


def test_live_search_uses_grounding_sources_not_model_citations(cfg, monkeypatch):
    import httpx
    from workbench import cloud
    from workbench.tools import news
    from workbench.tools.base import Ctx
    cloud.save(cfg, provider="gemini", key="AQ.k", model="gemini-flash-latest")
    resp = {"candidates": [{"content": {"parts": [{"text": "Pakistan won the 2nd Test on 2026-11-20 [7]."}]},
                            "groundingMetadata": {"webSearchQueries": ["pakistan test result"],
                                                  "groundingChunks": [{"web": {"title": "geo.tv", "uri": "https://geo.tv/x"}}]}}]}
    seen = []
    def handler(r):
        seen.append(json.loads(r.content))
        return httpx.Response(200, json=resp)
    monkeypatch.setattr(news, "dated_news", lambda q, w, n=8: [{"title": "T", "url": "https://n.com/a", "date": "2026-11-20T06:04",
                                                                "source": "Geo", "body": "b"}])
    real = news.grounded
    monkeypatch.setattr(news, "grounded", lambda ctx, q, w: real(ctx, q, w, client=httpx.Client(transport=httpx.MockTransport(handler))))
    out = news.live_search(Ctx(cfg, None), "pakistan cricket", "week")
    assert seen[0]["tools"] == [{"google_search": {}}] and "Today is" in seen[0]["contents"][0]["parts"][0]["text"]
    assert "[1] geo.tv - https://geo.tv/x" in out and "[7]" not in out.split("Sources")[1]              # only real sources listed
    assert "LIVE - fetched" in out and "2026-11-20T06:04 | Geo" in out


def test_live_words_skip_the_page_cache():
    from workbench.tools.web import is_live
    assert is_live("aaj ki taza khabar") and is_live("latest iphone price") and not is_live("how to cook biryani")


def test_videogen_wan_graph_omni_quota_and_catalog(cfg, tmp_path, monkeypatch):
    import httpx
    from workbench import videogen, cloud
    g = videogen.wan_graph("shot.png", "he slams the desk", "static", 480, 832, 73, 7)
    assert g["7"]["class_type"] == "Wan22ImageToVideoLatent" and g["7"]["inputs"]["length"] == 73 and g["4"]["inputs"]["image"] == "shot.png"
    assert g["12"]["class_type"] == "SaveVideo" and g["1"]["inputs"]["unet_name"].startswith("wan2.2_ti2v_5B")
    assert not videogen.wan_ready(cfg)                                                  # models not downloaded in tests
    cloud.save(cfg, provider="gemini", key="AQ.k")
    monkeypatch.setattr(videogen, "_OMNI_OFF_UNTIL", 0.0)
    calls = []
    free = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(1) or httpx.Response(429, json={"error": {}})))
    assert videogen.omni_clip(cfg, "x", tmp_path / "a.mp4", client=free) is None and videogen._OMNI_OFF_UNTIL > 0
    assert videogen.omni_clip(cfg, "x", tmp_path / "a.mp4", client=free) is None and len(calls) == 1      # not asked again
    import base64
    monkeypatch.setattr(videogen, "_OMNI_OFF_UNTIL", 0.0)
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"steps": [{"type": "model_output", "content": [
        {"type": "video", "mime_type": "video/mp4", "data": base64.b64encode(b"MP4DATA").decode()}]}]})))
    assert videogen.omni_clip(cfg, "x", tmp_path / "b.mp4", client=ok).read_bytes() == b"MP4DATA"
    assert "hands" in videogen.motion_prompt({"action": "he slams the desk", "move": "push_in"}, "dark room")
    from workbench.tools.repo_catalog import find
    assert find("real motion")[0][0] in ("Wan 2.2", "Gemini Omni Flash") and all(r[5] for r in find(kind="avatar"))


def test_montage_follows_the_users_focus_and_skip():
    from workbench.tools.montage import plan, words_of
    ev = [{"start": 10, "end": 16, "kills": 2, "kill_times": [12, 15], "label": "2k with Vandal on B", "hype": 8},
          {"start": 60, "end": 66, "kills": 1, "kill_times": [63], "label": "1k with Sheriff on A site", "hype": 5},
          {"start": 120, "end": 126, "kills": 1, "kill_times": [123], "label": "pistol round 1k", "hype": 6}]
    assert [s["label"] for s in plan(ev, [], 300, 8)] == ["2k with Vandal on B"]                     # no guidance: highest hype
    assert [s["label"] for s in plan(ev, [], 300, 8, tuple(words_of("sheriff kills")))] == ["1k with Sheriff on A site"]
    assert "pistol round 1k" not in [s["label"] for s in plan(ev, [], 300, 100, (), tuple(words_of("pistol round")))]


def test_hosted_video_engine_fal_queue_flow(cfg, tmp_path, monkeypatch):
    import httpx
    from workbench import videogen
    assert videogen.engine(cfg) is None
    e = videogen.save_engine(cfg, service="fal", key="fal_k", model="seedance-2.0", enabled=True)
    assert e["model"] == "bytedance/seedance-2.0/image-to-video"
    img = tmp_path / "s.png"
    img.write_bytes(b"\x89PNG")
    calls = []
    def handler(r):
        calls.append((r.method, str(r.url)))
        if r.method == "POST":
            body = json.loads(r.content)
            assert r.headers["authorization"] == "Key fal_k" and body["image_url"].startswith("data:image/png;base64,")
            if "generate_audio" in body:                                   # this model rejects an option: dropped and retried
                return httpx.Response(422, json={"detail": "generate_audio not allowed"})
            assert body["duration"] == "8" and body["aspect_ratio"] == "9:16"
            return httpx.Response(200, json={"request_id": "R1", "status_url": "https://queue.fal.run/x/requests/R1/status",
                                             "response_url": "https://queue.fal.run/x/requests/R1"})
        if r.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "COMPLETED"})
        if r.url.path.endswith("/R1"):
            return httpx.Response(200, json={"video": {"url": "https://v3.fal.media/files/clip.mp4"}})
        return httpx.Response(200, content=b"MP4CLIP")
    monkeypatch.setattr(videogen.time, "sleep", lambda s: None)
    out = videogen.hosted_clip(cfg, img, "he ducks a punch", tmp_path / "c.mp4", seconds=8,
                               client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out.read_bytes() == b"MP4CLIP" and sum(1 for m, _ in calls if m == "POST") == 2
    assert videogen.save_engine(cfg, enabled=False) is None                         # switched off
    beats = videogen.motion_prompt({"action": "a chase", "beats": ["he jumps a wall", "lands rolling"], "mood": "action"}, "alley")
    assert "Beats: he jumps a wall Then lands rolling" in beats and "impact" in beats
