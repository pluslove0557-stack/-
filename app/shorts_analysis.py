"""영상 분석: 타임코드 자막 + 댓글 -> 감정/훅/구조. 규칙 기반이 기본, 선택적으로 Claude 사용."""
import json
import os
import re

_VID = re.compile(r"(?:youtu\.be/|v=|shorts/|embed/)([A-Za-z0-9_-]{11})")
_TS = re.compile(r"^\s*\[(\d+):(\d{2})\]\s*(.*)$")

EMOTIONS = {
    "감동": ["감동", "눈물", "울었", "찡", "뭉클", "따뜻"],
    "웃음": ["ㅋㅋ", "웃겨", "웃음", "빵터", "개웃", "lol", "funny"],
    "놀람": ["헐", "대박", "미쳤", "소름", "놀라", "wow", "omg"],
    "공감": ["공감", "나도", "맞아", "ㄹㅇ", "인정", "relatable"],
    "귀여움": ["귀여", "귀엽", "사랑스", "cute", "aww"],
    "분노": ["화나", "열받", "분노", "짜증", "최악"],
}


def extract_video_id(url):
    m = _VID.search(url or "")
    return m.group(1) if m else None


def parse_timed_transcript(text):
    """`[m:ss] 문장` 줄들을 [{t, text}]로. 시간 없는 줄은 직전 항목에 이어붙인다."""
    items = []
    for line in (text or "").splitlines():
        m = _TS.match(line)
        if m:
            items.append({"t": int(m.group(1)) * 60 + int(m.group(2)), "text": m.group(3).strip()})
        elif line.strip() and items:
            items[-1]["text"] += " " + line.strip()
    return items


def parse_comments(text):
    """`좋아요수<TAB>댓글` 또는 댓글만 있는 줄들."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "\t" in line:
            likes, body = line.split("\t", 1)
            try:
                out.append({"likes": int(likes.replace(",", "")), "text": body.strip()})
                continue
            except ValueError:
                pass
        out.append({"likes": 0, "text": line})
    return out


def analyze_comments(comments):
    counts = {k: 0 for k in EMOTIONS}
    for c in comments:
        low = c["text"].lower()
        for emo, words in EMOTIONS.items():
            if any(w in low for w in words):
                counts[emo] += 1 + (1 if c["likes"] >= 100 else 0)
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    top = [e for e, n in ranked if n > 0][:3]
    top_comments = sorted(comments, key=lambda c: -c["likes"])[:3]
    return {"emotions": counts, "top_emotions": top, "top_comments": top_comments}


def analyze_rule(transcript, comments, duration=None):
    segs = parse_timed_transcript(transcript)
    cms = parse_comments(comments)
    cres = analyze_comments(cms)
    dur = duration or (segs[-1]["t"] + 3 if segs else 0)
    hook = next((s for s in segs if s["t"] <= 3), segs[0] if segs else None)
    return {
        "mode": "rule",
        "duration": dur,
        "hook": hook["text"] if hook else "",
        "segments": segs,
        "comment_analysis": cres,
        "why_viral": (
            "댓글 감정 상위: " + ", ".join(cres["top_emotions"]) if cres["top_emotions"]
            else "댓글에서 뚜렷한 감정 신호를 찾지 못함"
        ),
    }


def call_llm_json(prompt, client=None):
    """Claude에게 JSON 응답을 요청. client는 테스트용 주입 가능(.messages.create 호환)."""
    if client is None:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY 없음")
        import anthropic
        client = anthropic.Anthropic(api_key=key)
    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    resp = client.messages.create(model=model, max_tokens=2000,
                                  messages=[{"role": "user", "content": prompt}])
    text = "".join(getattr(b, "text", "") for b in resp.content)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("JSON 응답 없음")
    return json.loads(m.group(0))


def analyze(transcript, comments, duration=None, use_llm=False, client=None):
    base = analyze_rule(transcript, comments, duration)
    if not use_llm:
        return base
    prompt = (
        "다음 쇼츠의 타임코드 자막과 댓글을 보고 JSON으로만 답하세요. "
        '키: why_viral(문자열), hook(문자열), emphasis(문자열 배열).\n'
        f"자막:\n{transcript}\n댓글:\n{comments}"
    )
    try:
        data = call_llm_json(prompt, client)
    except Exception as e:  # 실패해도 규칙 모드로 폴백
        base["llm_error"] = str(e)
        return base
    base["mode"] = "llm"
    for k in ("why_viral", "hook", "emphasis"):
        if k in data:
            base[k] = data[k]
    return base
