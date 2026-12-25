"""ffmpeg 렌더: 9:16(1080x1920) 크롭 + 자막(SRT) + 선택 BGM."""
import os
import shutil
import subprocess
import tempfile


def ffmpeg_available():
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def has_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                        "stream=index", "-of", "csv=p=0", path], capture_output=True, text=True)
    return bool(r.stdout.strip())


def build_cmd(src, out, srt_name=None, bgm=None, src_has_audio=True):
    cmd = ["ffmpeg", "-y", "-i", src]
    if bgm:
        cmd += ["-i", bgm]
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    if srt_name:
        vf += f",subtitles={srt_name}"
    if bgm and src_has_audio:
        cmd += ["-filter_complex", f"[0:v]{vf}[v];[0:a][1:a]amix=inputs=2:duration=first[a]",
                "-map", "[v]", "-map", "[a]"]
    elif bgm:
        cmd += ["-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a", "-shortest"]
    else:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out]
    return cmd


def render(src, out, srt_text=None, bgm=None):
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg/ffprobe가 설치되어 있지 않음")
    src, out = os.path.abspath(src), os.path.abspath(out)
    bgm = os.path.abspath(bgm) if bgm else None
    with tempfile.TemporaryDirectory() as tmp:
        srt_name = None
        if srt_text:
            srt_name = "sub.srt"
            with open(os.path.join(tmp, srt_name), "w", encoding="utf-8") as f:
                f.write(srt_text)
        cmd = build_cmd(src, out, srt_name, bgm, has_audio(src))
        r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)  # cwd=tmp: 필터 경로 이스케이프 회피
        if r.returncode != 0:
            raise RuntimeError("ffmpeg 실패: " + r.stderr[-500:])
    return out
