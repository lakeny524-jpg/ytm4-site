import re, shutil, subprocess, threading, time, uuid
from pathlib import Path
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
WORK = ROOT / "work"
INBOX, OUTBOX = WORK / "uploads", WORK / "outputs"
for folder in (STATIC, INBOX, OUTBOX):
    folder.mkdir(parents=True, exist_ok=True)

APP_NAME = "youtube to mp4 YTM4"
MAX_BYTES = 500 * 1024 * 1024
TTL = 6 * 60 * 60
EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mpeg", ".mpg"}
HEIGHTS = {"original": None, "1080": 1080, "720": 720, "480": 480}
app = FastAPI(title=APP_NAME, version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
jobs = {}
lock = threading.Lock()

def ffmpeg_ok():
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

def safe_name(filename):
    stem = re.sub(r"[^\w가-힣 .()-]+", "_", Path(filename).stem, flags=re.UNICODE).strip(" ._")
    return (stem[:90] or "YTM4-video") + ".mp4"

def purge_old():
    cutoff = time.time() - TTL
    with lock:
        old = [key for key, job in jobs.items() if job["created"] < cutoff]
        for key in old:
            job = jobs.pop(key)
            for field in ("input", "output"):
                if job.get(field):
                    Path(job[field]).unlink(missing_ok=True)

def duration_of(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                       capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise RuntimeError("영상 파일을 읽을 수 없습니다. 파일이 손상되었는지 확인해주세요.")
    try:
        return max(float(p.stdout.strip()), 0.1)
    except ValueError as exc:
        raise RuntimeError("영상 길이를 확인할 수 없습니다.") from exc

def worker(job_id, source, quality, target, original_name):
    try:
        duration = duration_of(source)
        cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(source), "-map", "0:v:0", "-map", "0:a?",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
        height = HEIGHTS[quality]
        if height:
            cmd += ["-vf", f"scale=w='min(iw,{height}*16/9)':h='min(ih,{height})':force_original_aspect_ratio=decrease:force_divisible_by=2"]
        cmd += ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                "-progress", "pipe:1", "-nostats", str(target)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        for line in proc.stdout:
            if line.startswith("out_time_ms="):
                try:
                    pct = min(97, max(3, int(int(line.split("=", 1)[1]) / 1_000_000 / duration * 94) + 3))
                    with lock:
                        if job_id in jobs:
                            jobs[job_id].update(status="converting", progress=pct)
                except ValueError:
                    pass
        err = proc.stderr.read() if proc.stderr else ""
        code = proc.wait(timeout=60)
        if code or not target.exists() or target.stat().st_size == 0:
            raise RuntimeError(("MP4 변환에 실패했습니다. " + " ".join(err.splitlines()[-3:]))[-650:])
        with lock:
            if job_id in jobs:
                jobs[job_id].update(status="ready", progress=100, output=str(target),
                    output_name=safe_name(original_name), output_size=target.stat().st_size,
                    duration=round(duration, 1))
    except Exception as exc:
        with lock:
            if job_id in jobs:
                jobs[job_id].update(status="error", progress=0, error=str(exc)[:700])
    finally:
        source.unlink(missing_ok=True)

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

@app.get("/health")
def health():
    return {"status": "ok", "service": APP_NAME, "ffmpeg": ffmpeg_ok()}

@app.post("/api/convert")
async def convert(file: UploadFile = File(...), quality: str = Form("720"),
                  rights_confirmed: str = Form("false")):
    purge_old()
    if not ffmpeg_ok():
        raise HTTPException(503, "서버에 FFmpeg가 설치되어 있지 않습니다.")
    if rights_confirmed.lower() not in {"true", "1", "yes", "on"}:
        raise HTTPException(400, "영상에 대한 권리 또는 변환 허가를 확인해주세요.")
    if quality not in HEIGHTS:
        quality = "720"
    original = file.filename or "video.mp4"
    ext = Path(original).suffix.lower()
    if ext not in EXTENSIONS:
        raise HTTPException(415, "MP4, MOV, M4V, MKV, WEBM, AVI 영상 파일을 올려주세요.")
    job_id = uuid.uuid4().hex[:14]
    source, target = INBOX / (job_id + ext), OUTBOX / (job_id + ".mp4")
    total = 0
    try:
        with source.open("wb") as dst:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    source.unlink(missing_ok=True)
                    raise HTTPException(413, "파일은 최대 500MB까지 업로드할 수 있습니다.")
                dst.write(chunk)
    finally:
        await file.close()
    if total == 0:
        source.unlink(missing_ok=True)
        raise HTTPException(400, "빈 파일은 변환할 수 없습니다.")
    with lock:
        jobs[job_id] = {"job_id": job_id, "status": "queued", "progress": 1,
            "created": time.time(), "input": str(source), "output": None,
            "original_name": original, "quality": quality, "output_name": None,
            "output_size": 0, "error": None}
    threading.Thread(target=worker, args=(job_id, source, quality, target, original), daemon=True).start()
    return {"job_id": job_id, "status": "queued"}

@app.get("/api/status/{job_id}")
def status(job_id: str):
    with lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "작업이 만료되었거나 존재하지 않습니다.")
        return {k: v for k, v in job.items() if k not in {"created", "input", "output"}}

def ready(job_id):
    with lock:
        job = jobs.get(job_id)
        if not job or job["status"] != "ready" or not job.get("output"):
            raise HTTPException(404, "완료된 MP4 파일을 찾을 수 없습니다.")
        data = dict(job)
    path = Path(data["output"])
    if not path.is_file():
        raise HTTPException(410, "변환 파일이 삭제되었습니다. 다시 변환해주세요.")
    return data, path

def file_chunks(path, start, end):
    with path.open("rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining:
            chunk = f.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk

@app.get("/api/stream/{job_id}")
def stream(job_id: str, range_header: str | None = Header(default=None, alias="Range")):
    _, path = ready(job_id)
    size = path.stat().st_size
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    if range_header:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
        if not match:
            return JSONResponse(status_code=416, content={"detail": "잘못된 Range 요청입니다."}, headers={"Content-Range": f"bytes */{size}"})
        left, right = match.groups()
        start = int(left) if left else max(0, size - int(right or 0))
        end = min(int(right) if right else size - 1, size - 1)
        if start >= size or end < start:
            return JSONResponse(status_code=416, content={"detail": "요청 범위가 파일 크기를 벗어났습니다."}, headers={"Content-Range": f"bytes */{size}"})
        headers.update({"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(end-start+1)})
        return StreamingResponse(file_chunks(path, start, end), status_code=206, media_type="video/mp4", headers=headers)
    return FileResponse(path, media_type="video/mp4", headers=headers)

@app.get("/api/download/{job_id}")
def download(job_id: str):
    job, path = ready(job_id)
    return FileResponse(path, media_type="video/mp4",
        filename=job.get("output_name") or "YTM4-video.mp4", headers={"Cache-Control": "no-store"})
