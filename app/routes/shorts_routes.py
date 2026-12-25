import csv
import io
import os
import uuid

from flask import Blueprint, current_app, jsonify, render_template, request, send_file

from app import shorts_analysis, shorts_plan, shorts_render, shorts_sources, shorts_viral

shorts_bp = Blueprint("shorts", __name__)


def _json():
    return request.get_json(silent=True) or {}


def _llm_on(d):
    return bool(d.get("use_llm")) and bool(os.environ.get("ANTHROPIC_API_KEY"))


@shorts_bp.route("/")
def index():
    return render_template("shorts.html")


@shorts_bp.route("/sample")
def sample():
    path = os.path.join(current_app.config["SAMPLE_DIR"], "shorts_sample.csv")
    with open(path, encoding="utf-8-sig") as f:
        return jsonify({"csv": f.read()})


@shorts_bp.route("/viral", methods=["POST"])
def viral():
    rows = shorts_viral.parse_videos_csv(_json().get("csv", ""))
    if not rows:
        return jsonify({"error": "분석할 행이 없습니다. CSV 형식을 확인하세요."}), 400
    return jsonify(shorts_viral.analyze(rows))


@shorts_bp.route("/analyze", methods=["POST"])
def analyze():
    d = _json()
    res = shorts_analysis.analyze(d.get("transcript", ""), d.get("comments", ""),
                                  d.get("duration") or None, use_llm=_llm_on(d))
    return jsonify(res)


@shorts_bp.route("/plan", methods=["POST"])
def plan():
    d = _json()
    try:
        res = shorts_plan.build_plan(d.get("analysis") or {}, d.get("lang", "ko"),
                                     int(d.get("duration") or 30), d.get("emphasis", ""),
                                     use_llm=_llm_on(d))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(res)


@shorts_bp.route("/fit", methods=["POST"])
def fit():
    d = _json()
    lang = d.get("lang", "ko")
    if lang not in shorts_plan.LANG_MAX_CPS:
        return jsonify({"error": "지원하지 않는 언어"}), 400
    return jsonify({"fit": shorts_plan.fit_report(d.get("lines", []), lang, int(d.get("duration") or 30))})


@shorts_bp.route("/srt", methods=["POST"])
def srt():
    d = _json()
    text = shorts_plan.make_srt(d.get("lines", []), int(d.get("duration") or 30))
    return send_file(io.BytesIO(text.encode("utf-8")), mimetype="application/x-subrip",
                     as_attachment=True, download_name="subtitles.srt")


@shorts_bp.route("/sources/search", methods=["POST"])
def sources_search():
    d = _json()
    q, provider = d.get("query", "").strip(), d.get("provider", "youtube_cc")
    if not q:
        return jsonify({"error": "검색어를 입력하세요."}), 400
    try:
        if provider == "pexels":
            items = shorts_sources.search_pexels_videos(q, os.environ.get("PEXELS_API_KEY"))
        else:
            items = shorts_sources.search_youtube_cc(q, os.environ.get("YOUTUBE_API_KEY"))
    except shorts_sources.SourceSearchError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"items": items})


@shorts_bp.route("/sources/check", methods=["POST"])
def sources_check():
    return jsonify(shorts_sources.check_ledger(_json().get("entries", [])))


@shorts_bp.route("/sources/export", methods=["POST"])
def sources_export():
    data = shorts_sources.ledger_to_csv(_json().get("entries", []))
    return send_file(io.BytesIO(data), mimetype="text/csv", as_attachment=True,
                     download_name="source_ledger.csv")


@shorts_bp.route("/render", methods=["POST"])
def render():
    f = request.files.get("video")
    if not f:
        return jsonify({"error": "영상 파일이 필요합니다."}), 400
    entry = {"title": request.form.get("title") or f.filename, "kind": request.form.get("kind", "unknown"),
             "proof": request.form.get("proof", ""), "author": request.form.get("author", "")}
    ok, problems = shorts_sources.validate_entry(entry)
    if not ok:
        return jsonify({"error": "소스 장부 검증 실패: " + ", ".join(problems)}), 400
    if not shorts_render.ffmpeg_available():
        return jsonify({"error": "서버에 ffmpeg가 없습니다."}), 500
    token = uuid.uuid4().hex[:8]
    src = os.path.join(current_app.config["UPLOAD_DIR"], f"shorts_{token}.mp4")
    out = os.path.join(current_app.config["OUTPUT_DIR"], f"shorts_{token}.mp4")
    f.save(src)
    bgm = None
    b = request.files.get("bgm")
    if b:
        bgm = os.path.join(current_app.config["UPLOAD_DIR"], f"shorts_{token}_bgm")
        b.save(bgm)
    try:
        shorts_render.render(src, out, request.form.get("srt") or None, bgm)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 500
    finally:
        for p in (src, bgm):
            if p and os.path.exists(p):
                os.remove(p)
    return send_file(out, mimetype="video/mp4", as_attachment=True, download_name="shorts_9x16.mp4")
