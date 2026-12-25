"""재해석·현지화 기획: 원본 대사를 복사하지 않고 내 해설/관점을 더하는 구성안을 만든다."""
import math

from app.shorts_analysis import call_llm_json

LANG_MAX_CPS = {"ko": 8.0, "ja": 7.0, "en": 17.0}  # 초당 글자 수 상한
LANG_NAMES = {"ko": "한국어", "ja": "일본어", "en": "영어"}

BEATS = [("훅", 0.0, 0.15), ("전개", 0.15, 0.60), ("반전·절정", 0.60, 0.85), ("여운", 0.85, 1.0)]


def beat_structure(duration):
    return [{"name": n, "start": round(duration * a, 1), "end": round(duration * b, 1)} for n, a, b in BEATS]


def fit_report(lines, lang, duration):
    """lines: [{t, text}] 자막. 언어별 글자 수 예산을 넘으면 too_long."""
    cap = LANG_MAX_CPS[lang]
    out = []
    for i, ln in enumerate(lines):
        end = lines[i + 1]["t"] if i + 1 < len(lines) else duration
        span = max(end - ln["t"], 0.5)
        budget = math.floor(cap * span)
        n = len(ln["text"])
        out.append({"t": ln["t"], "chars": n, "budget": budget, "too_long": n > budget,
                    "cut": max(n - budget, 0), "text": ln["text"]})
    return out


def _ts(sec):
    ms = int(round((sec - int(sec)) * 1000))
    s = int(sec)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d},{ms:03d}"


def make_srt(lines, duration):
    parts = []
    for i, ln in enumerate(lines):
        end = lines[i + 1]["t"] if i + 1 < len(lines) else duration
        parts.append(f"{i + 1}\n{_ts(ln['t'])} --> {_ts(max(end - 0.05, ln['t'] + 0.5))}\n{ln['text']}\n")
    return "\n".join(parts)


def channel_signal_checklist(lang):
    name = LANG_NAMES.get(lang, lang)
    return [
        f"{name} 음성/자막으로 제작 (YouTube는 음성·자막 언어로 타깃 국가를 판단)",
        f"{name} 전용 채널 사용 (국가별 채널 분리)",
        f"제목·설명·태그도 {name}로 작성",
        "원본에 없는 내 해설/분석/반응을 추가 (재사용 콘텐츠는 부가가치 필요)",
        "원본 대사·자막·장면 묘사를 그대로 옮기지 않기",
    ]


def build_prompt(analysis, lang, emphasis=""):
    return (
        f"쇼츠 재해석 기획안을 {LANG_NAMES.get(lang, lang)}로 JSON으로 작성하세요.\n"
        "규칙: 원본 대사·자막·장면 묘사를 그대로 복사하지 말고, 내 관점의 해설을 새로 쓰세요. "
        f"언어별 글자 수 상한: 초당 {LANG_MAX_CPS[lang]}자.\n"
        f"원본 훅: {analysis.get('hook', '')}\n시청자 반응: {analysis.get('why_viral', '')}\n"
        f"강조점: {emphasis}\n"
        '키: title, segments([{t(초), text}]), bgm(문자열).'
    )


def skeleton_segments(duration, lang, emphasis=""):
    """LLM 없이 쓰는 뼈대: 빈칸 안내문이 들어간 구간 목록."""
    hints = {
        "훅": "첫 3초에 던질 질문/반전 한 문장",
        "전개": "상황을 내 말로 요약 + 내 해설",
        "반전·절정": "가장 놀라운 지점에 대한 내 반응/분석",
        "여운": "한 줄 결론 + 구독 유도",
    }
    return [{"t": b["start"], "beat": b["name"],
             "text": f"[{b['name']}] {hints[b['name']]}" + (f" (강조: {emphasis})" if emphasis else "")}
            for b in beat_structure(duration)]


def build_plan(analysis, lang, duration, emphasis="", use_llm=False, client=None):
    if lang not in LANG_MAX_CPS:
        raise ValueError(f"지원하지 않는 언어: {lang}")
    plan = {"lang": lang, "duration": duration, "beats": beat_structure(duration),
            "checklist": channel_signal_checklist(lang), "mode": "skeleton"}
    segs = skeleton_segments(duration, lang, emphasis)
    if use_llm:
        try:
            data = call_llm_json(build_prompt(analysis, lang, emphasis), client)
            if data.get("segments"):
                segs = data["segments"]
                plan["mode"] = "llm"
                plan["title"] = data.get("title", "")
                plan["bgm"] = data.get("bgm", "")
        except Exception as e:
            plan["llm_error"] = str(e)
    plan["segments"] = segs
    plan["fit"] = fit_report([{"t": s["t"], "text": s["text"]} for s in segs], lang, duration)
    return plan
