"""재바이럴(re-viral) 쇼츠 발굴: 같은 영상이 채널/국가/시기를 바꿔 다시 터지는 패턴을 찾는다.

입력은 사용자가 직접 모은 CSV(제목,채널,구독자수,조회수,업로드일,길이초,언어,자막유무,그룹,URL).
외부 수집은 하지 않고, 수집된 목록을 분석만 한다.
"""
import csv
import difflib
import io
import math
import re
from datetime import date, datetime

SIM_THRESHOLD = 0.72
DURATION_GAP = 3

_HASHTAG = re.compile(r"#\S+")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)


def _to_int(v, default=0):
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def _to_date(v):
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_videos_csv(text):
    """CSV 텍스트 -> dict 리스트. BOM 허용, 제목 없는 행은 버린다."""
    text = (text or "").lstrip("\ufeff")
    rows = []
    for raw in csv.DictReader(io.StringIO(text)):
        title = (raw.get("제목") or raw.get("title") or "").strip()
        if not title:
            continue
        rows.append({
            "title": title,
            "channel": (raw.get("채널") or raw.get("channel") or "").strip(),
            "subs": _to_int(raw.get("구독자수") or raw.get("subs")),
            "views": _to_int(raw.get("조회수") or raw.get("views")),
            "uploaded": _to_date(raw.get("업로드일") or raw.get("uploaded")),
            "duration": _to_int(raw.get("길이초") or raw.get("duration")),
            "lang": (raw.get("언어") or raw.get("lang") or "").strip().lower(),
            "has_subs": (raw.get("자막유무") or "").strip().lower() in ("y", "yes", "o", "true", "1", "있음"),
            "group": (raw.get("그룹") or raw.get("group") or "").strip(),
            "url": (raw.get("URL") or raw.get("url") or "").strip(),
        })
    return rows


def normalize_title(title):
    t = _HASHTAG.sub(" ", title or "")
    t = _NON_WORD.sub(" ", t).lower()
    return re.sub(r"\s+", " ", t).strip()


def enrich(rows, today=None):
    today = today or date.today()
    out = []
    for r in rows:
        r = dict(r)
        subs = max(r["subs"], 1)
        r["outlier"] = round(r["views"] / subs, 2)
        r["age_days"] = (today - r["uploaded"]).days if r["uploaded"] else None
        age = max(r["age_days"] or 1, 1)
        r["vph"] = round(r["views"] / (age * 24), 2)
        r["norm"] = normalize_title(r["title"])
        out.append(r)
    return out


def _similar(a, b):
    if a["group"] and a["group"] == b["group"]:
        return True
    if a["group"] and b["group"] and a["group"] != b["group"]:
        return False
    if not a["norm"] or not b["norm"]:
        return False
    if abs(a["duration"] - b["duration"]) > DURATION_GAP and a["duration"] and b["duration"]:
        return False
    return difflib.SequenceMatcher(None, a["norm"], b["norm"]).ratio() >= SIM_THRESHOLD


def cluster_reviral(rows):
    """유사 제목+길이 또는 그룹 컬럼으로 묶고, 채널 2개 이상인 묶음만 재바이럴 후보로 반환."""
    clusters = []
    for r in rows:
        for c in clusters:
            if any(_similar(r, m) for m in c):
                c.append(r)
                break
        else:
            clusters.append([r])
    return [c for c in clusters if len({m["channel"] for m in c}) >= 2]


def score_cluster(members):
    total = sum(m["views"] for m in members)
    channels = len({m["channel"] for m in members})
    langs = len({m["lang"] for m in members if m["lang"]})
    dates = [m["uploaded"] for m in members if m["uploaded"]]
    span = (max(dates) - min(dates)).days if len(dates) >= 2 else 0
    score = math.log10(max(total, 1)) * 10 + channels * 5 + min(span / 180, 2) * 5 + langs * 4
    return round(score, 1)


FORMULA = "점수 = log10(총조회수)×10 + 채널수×5 + min(간격일/180, 2)×5 + 언어수×4"


def analyze(rows, today=None):
    rows = enrich(rows, today)
    clusters = []
    for members in cluster_reviral(rows):
        dates = [m["uploaded"] for m in members if m["uploaded"]]
        clusters.append({
            "score": score_cluster(members),
            "title": max(members, key=lambda m: m["views"])["title"],
            "channels": sorted({m["channel"] for m in members}),
            "languages": sorted({m["lang"] for m in members if m["lang"]}),
            "total_views": sum(m["views"] for m in members),
            "span_days": (max(dates) - min(dates)).days if len(dates) >= 2 else 0,
            "members": [
                {k: (v.isoformat() if isinstance(v, date) else v) for k, v in m.items() if k != "norm"}
                for m in sorted(members, key=lambda m: -m["views"])
            ],
        })
    clusters.sort(key=lambda c: -c["score"])
    outliers = sorted(rows, key=lambda r: -r["outlier"])[:10]
    outliers = [
        {"title": r["title"], "channel": r["channel"], "views": r["views"], "subs": r["subs"],
         "outlier": r["outlier"], "vph": r["vph"], "url": r["url"]}
        for r in outliers
    ]
    return {"count": len(rows), "clusters": clusters, "outliers": outliers, "formula": FORMULA}
