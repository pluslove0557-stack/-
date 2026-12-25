import io
import os
import subprocess
from datetime import date

import pytest

from app import create_app, shorts_analysis, shorts_plan, shorts_render, shorts_sources, shorts_viral

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = open(os.path.join(ROOT, "data", "sample", "shorts_sample.csv"), encoding="utf-8").read()
TODAY = date(2025, 12, 1)


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


# ---- viral
def test_parse_and_normalize():
    rows = shorts_viral.parse_videos_csv("\ufeff" + SAMPLE)
    assert len(rows) == 5 and rows[0]["views"] == 2400000
    assert shorts_viral.normalize_title("Dog waiting! #viral 🐶") == "dog waiting"


def test_cluster_reviral_cross_language_via_group():
    res = shorts_viral.analyze(shorts_viral.parse_videos_csv(SAMPLE), TODAY)
    assert res["clusters"], "재바이럴 묶음이 있어야 함"
    top = res["clusters"][0]
    assert len(top["channels"]) >= 2 and top["score"] > 0


def test_similar_titles_cluster_without_group():
    rows = shorts_viral.parse_videos_csv(
        "제목,채널,구독자수,조회수,업로드일,길이초\n강아지 기다리는 영상 #a,A,10,1000,2025-01-01,20\n강아지 기다리는 영상 #b,B,10,2000,2025-06-01,21\n")
    assert len(shorts_viral.analyze(rows, TODAY)["clusters"]) == 1


def test_different_groups_never_merge():
    rows = shorts_viral.enrich(shorts_viral.parse_videos_csv(
        "제목,채널,구독자수,조회수,업로드일,길이초,그룹\n같은 제목,A,1,1,2025-01-01,10,g1\n같은 제목,B,1,1,2025-01-01,10,g2\n"), TODAY)
    assert shorts_viral.cluster_reviral(rows) == []


def test_outlier_ranking():
    res = shorts_viral.analyze(shorts_viral.parse_videos_csv(SAMPLE), TODAY)
    assert res["outliers"][0]["outlier"] >= res["outliers"][-1]["outlier"]
    assert res["outliers"][0]["outlier"] == 225.0  # 1,800,000 / 8,000


# ---- analysis
TR = "[0:00] 강아지가 문 앞에 앉아 있어요\n[0:03] 주인이 돌아오자\n[0:10] 꼬리를 흔들어요"
CM = "500\t눈물 났어요 감동\n20\tㅋㅋ 귀여워\n3\t그냥 그래요"


def test_extract_video_id():
    assert shorts_analysis.extract_video_id("https://youtu.be/cUSfPcTnCmQ?si=x") == "cUSfPcTnCmQ"
    assert shorts_analysis.extract_video_id("nothing") is None


def test_parse_transcript_and_comments():
    segs = shorts_analysis.parse_timed_transcript(TR)
    assert [s["t"] for s in segs] == [0, 3, 10]
    cms = shorts_analysis.parse_comments(CM)
    assert cms[0]["likes"] == 500 and cms[2]["likes"] == 3


def test_rule_analysis_emotions():
    r = shorts_analysis.analyze(TR, CM)
    assert r["mode"] == "rule" and "감동" in r["comment_analysis"]["top_emotions"]
    assert r["hook"].startswith("강아지")


class FakeClient:
    def __init__(self, text, fail=False):
        self.text, self.fail = text, fail
        self.messages = self

    def create(self, **kw):
        if self.fail:
            raise RuntimeError("boom")
        blk = type("B", (), {"text": self.text})()
        return type("R", (), {"content": [blk]})()


def test_llm_mode_and_fallback():
    ok = shorts_analysis.analyze(TR, CM, use_llm=True, client=FakeClient('{"why_viral":"기다림","hook":"훅"}'))
    assert ok["mode"] == "llm" and ok["why_viral"] == "기다림"
    bad = shorts_analysis.analyze(TR, CM, use_llm=True, client=FakeClient("", fail=True))
    assert bad["mode"] == "rule" and "llm_error" in bad


# ---- plan
def test_beats_and_fit():
    b = shorts_plan.beat_structure(60)
    assert [x["name"] for x in b][0] == "훅" and b[-1]["end"] == 60
    lines = [{"t": 0, "text": "가" * 40}, {"t": 5, "text": "짧다"}]
    rep = shorts_plan.fit_report(lines, "ja", 10)
    assert rep[0]["budget"] == 35 and rep[0]["too_long"] and rep[0]["cut"] == 5
    assert not rep[1]["too_long"]


def test_srt_format():
    srt = shorts_plan.make_srt([{"t": 0, "text": "안녕"}, {"t": 2, "text": "반가워"}], 5)
    assert "00:00:00,000 --> 00:00:01,950" in srt and "2\n00:00:02,000" in srt


def test_plan_skeleton_and_llm():
    an = shorts_analysis.analyze(TR, CM)
    sk = shorts_plan.build_plan(an, "en", 30, "기다림")
    assert sk["mode"] == "skeleton" and len(sk["segments"]) == 4 and sk["checklist"]
    llm = shorts_plan.build_plan(an, "en", 30, use_llm=True,
                                 client=FakeClient('{"title":"T","segments":[{"t":0,"text":"My take"}]}'))
    assert llm["mode"] == "llm" and llm["title"] == "T"
    with pytest.raises(ValueError):
        shorts_plan.build_plan(an, "fr", 30)


def test_prompt_forbids_copying():
    assert "복사하지" in shorts_plan.build_prompt({"hook": "x"}, "ko")


# ---- sources
def test_validate_entry_rules():
    assert not shorts_sources.validate_entry({"title": "a", "kind": "unknown"})[0]
    assert not shorts_sources.validate_entry({"title": "a", "kind": "stock"})[0]
    assert not shorts_sources.validate_entry({"title": "a", "kind": "cc_by", "proof": "u"})[0]
    assert shorts_sources.validate_entry({"title": "a", "kind": "cc_by", "proof": "u", "author": "me"})[0]
    assert shorts_sources.validate_entry({"title": "a", "kind": "own"})[0]


def test_ledger_and_csv():
    entries = [{"title": "a", "kind": "own"}, {"title": "b", "kind": "unknown"}]
    res = shorts_sources.check_ledger(entries)
    assert res["usable"] == 1 and res["blocked"] == 1
    assert shorts_sources.ledger_to_csv(entries).startswith("\ufeff".encode("utf-8"))


class FakeSession:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def get(self, *a, **k):
        self.kw = k
        return type("R", (), {"status_code": self.status, "json": lambda s: self.payload})()


def test_source_search_with_fake_session():
    s = FakeSession({"items": [{"id": {"videoId": "abc"}, "snippet": {"title": "t", "channelTitle": "c"}}]})
    items = shorts_sources.search_youtube_cc("dog", "KEY", session=s)
    assert items[0]["kind"] == "cc_by" and s.kw["params"]["videoLicense"] == "creativeCommon"
    p = shorts_sources.search_pexels_videos("dog", "KEY", session=FakeSession({"videos": [{"id": 1, "url": "https://p/x/", "user": {"name": "u"}}]}))
    assert p[0]["kind"] == "stock"
    with pytest.raises(shorts_sources.SourceSearchError):
        shorts_sources.search_youtube_cc("dog", None)
    with pytest.raises(shorts_sources.SourceSearchError):
        shorts_sources.search_pexels_videos("dog", "K", session=FakeSession({}, 500))


# ---- routes
def test_routes_basic(client):
    assert client.get("/shorts/").status_code == 200
    assert "제목" in client.get("/shorts/sample").get_json()["csv"]
    assert client.post("/shorts/viral", json={"csv": ""}).status_code == 400
    r = client.post("/shorts/viral", json={"csv": SAMPLE})
    assert r.status_code == 200 and r.get_json()["clusters"]
    assert client.post("/shorts/analyze", json={"transcript": TR, "comments": CM}).get_json()["mode"] == "rule"
    assert client.post("/shorts/plan", json={"lang": "xx"}).status_code == 400
    assert client.post("/shorts/fit", json={"lang": "ko", "lines": [{"t": 0, "text": "가"}]}).status_code == 200
    assert client.post("/shorts/srt", json={"lines": [{"t": 0, "text": "a"}]}).status_code == 200
    assert client.post("/shorts/sources/check", json={"entries": [{"title": "a", "kind": "unknown"}]}).get_json()["blocked"] == 1
    assert client.post("/shorts/sources/export", json={"entries": []}).status_code == 200
    assert client.post("/shorts/sources/search", json={"query": ""}).status_code == 400


def test_home_and_nav_show_shorts(client):
    html = client.get("/").get_data(as_text=True)
    assert "쇼츠 스튜디오" in html and "6가지" in html


# ---- render
def test_render_route_blocks_without_proof(client):
    data = {"video": (io.BytesIO(b"x"), "a.mp4"), "kind": "unknown"}
    assert client.post("/shorts/render", data=data, content_type="multipart/form-data").status_code == 400
    data = {"video": (io.BytesIO(b"x"), "a.mp4"), "kind": "stock", "proof": ""}
    r = client.post("/shorts/render", data=data, content_type="multipart/form-data")
    assert r.status_code == 400 and "증빙" in r.get_json()["error"]


needs_ffmpeg = pytest.mark.skipif(not shorts_render.ffmpeg_available(), reason="ffmpeg 없음")


def _make(path, audio=True):
    cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=24:duration=2"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    subprocess.run(cmd + ["-pix_fmt", "yuv420p", str(path)], check=True, capture_output=True)


def _size(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return r.stdout.strip()


@needs_ffmpeg
def test_render_9x16_with_subs_and_bgm(tmp_path):
    src, bgm, out = tmp_path / "s.mp4", tmp_path / "b.wav", tmp_path / "o.mp4"
    _make(src)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(bgm)], check=True, capture_output=True)
    shorts_render.render(str(src), str(out), shorts_plan.make_srt([{"t": 0, "text": "hello"}], 2), str(bgm))
    assert _size(out) == "1080,1920"


@needs_ffmpeg
def test_render_silent_input_with_bgm(tmp_path):
    src, bgm, out = tmp_path / "s.mp4", tmp_path / "b.wav", tmp_path / "o.mp4"
    _make(src, audio=False)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(bgm)], check=True, capture_output=True)
    shorts_render.render(str(src), str(out), None, str(bgm))
    assert _size(out) == "1080,1920"


@needs_ffmpeg
def test_render_route_end_to_end(client, tmp_path):
    src = tmp_path / "s.mp4"
    _make(src)
    data = {"video": (open(src, "rb"), "s.mp4"), "kind": "own", "srt": shorts_plan.make_srt([{"t": 0, "text": "hi"}], 2)}
    r = client.post("/shorts/render", data=data, content_type="multipart/form-data")
    assert r.status_code == 200 and r.mimetype == "video/mp4"
    (tmp_path / "o.mp4").write_bytes(r.data)
    assert _size(tmp_path / "o.mp4") == "1080,1920"
