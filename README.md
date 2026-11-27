# youtube to mp4 YTM4

YTM4는 YouTube 링크 미리보기와 사용 권한이 있는 영상 파일의 MP4 변환·웹 재생·다운로드를 제공하는 웹 앱입니다.

> YouTube URL은 공식 임베드 플레이어로 미리보기만 합니다. 임의의 YouTube 영상을 추출하거나 다운로드하지 않습니다. 본인 영상은 YouTube Studio 또는 Google Takeout에서 받은 원본 파일을 업로드하세요.

## 기능
- YouTube / youtu.be / Shorts 링크 미리보기
- MP4, MOV, M4V, MKV, WEBM, AVI 업로드
- FFmpeg 기반 MP4(H.264/AAC) 변환
- 원본 크기 유지 또는 1080p/720p/480p 출력
- 변환 진행률 표시, 웹 재생, MP4 다운로드
- 모바일 반응형 UI

## 로컬 실행
필수: Python 3.10+, FFmpeg/ffprobe

```bash
# Windows: winget install Gyan.FFmpeg
# macOS: brew install ffmpeg
# Ubuntu/Debian: sudo apt install ffmpeg
python -m venv .venv
# PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

http://127.0.0.1:8000 에 접속하세요.

## Render 배포
1. GitHub 저장소를 Render에 연결합니다.
2. New > Blueprint에서 이 저장소를 선택합니다.
3. render.yaml의 ytm4-youtube-to-mp4 서비스를 생성합니다.
4. 배포 완료 후 Render가 발급한 onrender.com 주소로 접속합니다.

업로드 제한은 기본 500MB이며 변환 파일은 서버에 최대 6시간 보관됩니다. 무료 서비스의 임시 디스크는 재시작 시 파일이 사라질 수 있습니다.

## 저작권 안내
본인이 소유하거나 변환·다운로드할 권한을 가진 파일만 업로드하세요. YouTube 이용약관은 서비스가 명시적으로 허용하거나 필요한 권한을 받은 경우 외 콘텐츠의 다운로드·복제 및 서비스 보호 기능 우회를 제한합니다.
