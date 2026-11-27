# Tube2MP4 Studio

유튜브 링크를 입력하면 MP4로 변환하여 웹 브라우저에서 바로 재생하고 다운로드할 수 있는 웹 애플리케이션입니다.

## 사전 준비

1. **Python 3.9 이상**
2. **FFmpeg** (고화질 영상과 오디오를 MP4로 병합하기 위해 필요)
   - macOS: `brew install ffmpeg`
   - Ubuntu/Debian: `sudo apt install ffmpeg`
   - Windows: `winget install Gyan.FFmpeg`

## 설치 및 실행

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

실행 후 브라우저에서 `http://localhost:8000` 에 접속하세요.
