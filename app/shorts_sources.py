"""소스 장부: 출처가 불분명한 영상은 막고, 증빙이 필요한 출처는 증빙을 요구한다.

다른 사람의 바이럴 쇼츠를 내려받아 재업로드하는 방식은 저작권 침해 및 YouTube 약관 위험이 있어
의도적으로 구현하지 않는다. 대신 합법 소스(내 영상/AI생성/스톡/CC/허락)만 장부에 올릴 수 있다.
"""
import csv
import io

KINDS = {
    "own": "내가 직접 촬영/제작",
    "ai_generated": "AI 생성(내 계정)",
    "stock": "스톡 영상(라이선스)",
    "cc_by": "Creative Commons BY",
    "permission": "원작자 서면 허락",
    "unknown": "출처 불명",
}
USABLE_KINDS = {"own", "ai_generated", "stock", "cc_by", "permission"}
PROOF_REQUIRED = {"stock", "cc_by", "permission"}


class SourceSearchError(Exception):
    pass


def validate_entry(e):
    """장부 한 줄 검증 -> (ok, problems)."""
    problems = []
    kind = (e.get("kind") or "").strip()
    if kind not in KINDS:
        problems.append("출처 종류가 올바르지 않음")
    elif kind == "unknown":
        problems.append("출처 불명 영상은 사용할 수 없음")
    if kind in PROOF_REQUIRED and not (e.get("proof") or "").strip():
        problems.append("증빙(라이선스 URL/허락 문서) 필요")
    if kind == "cc_by" and not (e.get("author") or "").strip():
        problems.append("CC BY는 원작자 표기 필요")
    if not (e.get("title") or "").strip():
        problems.append("제목 없음")
    return (not problems, problems)


def attribution_text(e):
    if e.get("kind") != "cc_by":
        return ""
    return f'"{e.get("title", "")}" by {e.get("author", "")} ({e.get("proof", "")}) / CC BY'


def check_ledger(entries):
    rows, bad = [], 0
    for e in entries:
        ok, problems = validate_entry(e)
        bad += 0 if ok else 1
        rows.append({**e, "ok": ok, "problems": problems, "attribution": attribution_text(e)})
    return {"rows": rows, "total": len(rows), "blocked": bad, "usable": len(rows) - bad}


def ledger_to_csv(entries):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["제목", "종류", "작성자", "증빙", "URL", "표기문구", "사용가능"])
    for e in check_ledger(entries)["rows"]:
        w.writerow([e.get("title", ""), e.get("kind", ""), e.get("author", ""), e.get("proof", ""),
                    e.get("url", ""), e["attribution"], "O" if e["ok"] else "X"])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _session(session):
    if session is not None:
        return session
    import requests
    return requests


def search_youtube_cc(query, api_key, session=None, limit=10):
    """YouTube Data API: Creative Commons 라이선스 영상만 검색."""
    if not api_key:
        raise SourceSearchError("YOUTUBE_API_KEY 없음")
    r = _session(session).get(
        "https://www.googleapis.com/youtube/v3/search",
        params={"part": "snippet", "q": query, "type": "video", "videoLicense": "creativeCommon",
                "maxResults": limit, "key": api_key}, timeout=15)
    if r.status_code != 200:
        raise SourceSearchError(f"YouTube API 오류 {r.status_code}")
    out = []
    for it in r.json().get("items", []):
        vid = it.get("id", {}).get("videoId")
        sn = it.get("snippet", {})
        out.append({"title": sn.get("title", ""), "author": sn.get("channelTitle", ""),
                    "url": f"https://www.youtube.com/watch?v={vid}", "kind": "cc_by",
                    "proof": f"https://www.youtube.com/watch?v={vid} (Creative Commons 라이선스 표시)"})
    return out


def search_pexels_videos(query, api_key, session=None, limit=10):
    if not api_key:
        raise SourceSearchError("PEXELS_API_KEY 없음")
    r = _session(session).get("https://api.pexels.com/videos/search",
                              params={"query": query, "per_page": limit, "orientation": "portrait"},
                              headers={"Authorization": api_key}, timeout=15)
    if r.status_code != 200:
        raise SourceSearchError(f"Pexels API 오류 {r.status_code}")
    out = []
    for v in r.json().get("videos", []):
        out.append({"title": v.get("url", "").rstrip("/").split("/")[-1] or f"pexels-{v.get('id')}",
                    "author": v.get("user", {}).get("name", ""), "url": v.get("url", ""),
                    "kind": "stock", "proof": "https://www.pexels.com/license/"})
    return out
