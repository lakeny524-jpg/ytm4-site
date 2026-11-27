import os
import re
import threading
import uuid
from pathlib import Path
from typing import Dict, Optional

import yt_dlp
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
STATIC_DIR = BASE_DIR / "static"
DOWNLOAD_DIR.mkdir(exist_ok=True)
STATIC_DIR.mkdir(exist_ok=True)

app = FastAPI(title="youtube to mp4 YTM4")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

jobs: Dict[str, dict] = {}
jobs_lock = threading.Lock()


class InfoRequest(BaseModel):
    url: str


class ConvertRequest(BaseModel):
    url: str
    quality: str = "720"


YOUTUBE_REGEX = re.compile(
    r"^(https?://)?(www\.|m\.)?(youtube\.com/(watch\?v=|shorts/|embed/)|youtu\.be/)[\w\-]{11}"
)


def validate_youtube_url(url: str) -> str:
    cleaned = url.strip()
    if not YOUTUBE_REGEX.match(cleaned):
        raise HTTPException(status_code=400, detail="유효한 유튜브 링크를 입력해주세요.")
    return cleaned


def sanitize_filename(name: str) -> str:
    safe = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return safe[:100] or "youtube_video"


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "youtube to mp4 YTM4"}


@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


@app.post("/api/info")
def get_video_info(payload: InfoRequest):
    url = validate_youtube_url(payload.url)
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"영상 정보를 불러오지 못했습니다: {exc}")

    heights = sorted(
        {
            f.get("height")
            for f in info.get("formats", [])
            if f.get("height") and f.get("vcodec") != "none"
        },
        reverse=True,
    )
    available_qualities = [str(h) for h in heights if h in (1080, 720, 480, 360)]
    if not available_qualities:
        available_qualities = ["720", "480", "360"]

    return {
        "id": info.get("id"),
        "title": info.get("title", "제목 없음"),
        "uploader": info.get("uploader", "알 수 없음"),
        "duration": info.get("duration", 0),
        "thumbnail": info.get("thumbnail", ""),
        "qualities": available_qualities,
    }


def run_conversion(job_id: str, url: str, quality: str):
    output_template = str(DOWNLOAD_DIR / f"{job_id}.%(ext)s")

    def progress_hook(d: dict):
        with jobs_lock:
            job = jobs.get(job_id)
            if not job:
                return
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = int((downloaded / total) * 85) if total else 30
                job["status"] = "downloading"
                job["progress"] = min(max(pct, 5), 85)
            elif d["status"] == "finished":
                job["status"] = "converting"
                job["progress"] = 90

    ydl_opts = {
        "format": (
            f"bestvideo[height<={quality}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best"
        ),
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "postprocessor_args": {"ffmpeg": ["-movflags", "+faststart"]},
        "progress_hooks": [progress_hook],
        "quiet": True,
        "no_warnings": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = sanitize_filename(info.get("title", "video"))
            mp4_path = DOWNLOAD_DIR / f"{job_id}.mp4"
            if not mp4_path.exists():
                candidates = list(DOWNLOAD_DIR.glob(f"{job_id}.*"))
                if not candidates:
                    raise RuntimeError("변환된 MP4 파일을 찾을 수 없습니다.")
                mp4_path = candidates[0]

            with jobs_lock:
                jobs[job_id].update(
                    {
                        "status": "ready",
                        "progress": 100,
                        "title": info.get("title", title),
                        "filename": f"{title}.mp4",
                        "filepath": str(mp4_path),
                        "file_size": mp4_path.stat().st_size,
                    }
                )
    except Exception as exc:
        with jobs_lock:
            if job_id in jobs:
                jobs[job_id].update({"status": "error", "error": str(exc)})


@app.post("/api/convert")
def start_conversion(payload: ConvertRequest):
    url = validate_youtube_url(payload.url)
    quality = payload.quality if payload.quality in ("1080", "720", "480", "360") else "720"
    job_id = uuid.uuid4().hex[:12]

    with jobs_lock:
        jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "quality": quality,
            "title": "",
            "filename": "",
            "filepath": "",
            "file_size": 0,
            "error": None,
        }

    thread = threading.Thread(target=run_conversion, args=(job_id, url, quality), daemon=True)
    thread.start()
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/status/{job_id}")
def get_status(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
        return {k: v for k, v in job.items() if k != "filepath"}


def iter_file_range(path: Path, start: int, end: int, chunk_size: int = 1024 * 512):
    with path.open("rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = f.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@app.get("/api/stream/{job_id}")
def stream_video(job_id: str, request: Request):
    with jobs_lock:
        job = jobs.get(job_id)
    if not job or job["status"] != "ready":
        raise HTTPException(status_code=404, detail="재생 가능한 영상이 없습니다.")

    file_path = Path(job["filepath"])
    file_size = file_path.stat().st_size
    range_header: Optional[str] = request.headers.get("range")

    if range_header:
        match = re.match(r"bytes=(\d+)-(\d*)", range_header)
        if match:
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else file_size - 1
            end = min(end, file_size - 1)
            headers = {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
            }
            return StreamingResponse(
                iter_file_range(file_path, start, end),
                status_code=206,
                media_type="video/mp4",
                headers=headers,
            )

    return FileResponse(file_path, media_type="video/mp4", headers={"Accept-Ranges": "bytes"})


@app.get("/api/download/{job_id}")
def download_video(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
    if not job or job["status"] != "ready":
        raise HTTPException(status_code=404, detail="다운로드 가능한 파일이 없습니다.")

    file_path = Path(job["filepath"])
    return FileResponse(
        path=file_path,
        media_type="video/mp4",
        filename=job["filename"] or f"{job_id}.mp4",
    )
