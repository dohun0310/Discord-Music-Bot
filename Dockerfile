FROM python:3.14-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      gcc \
      libffi-dev \
      build-essential \
      ffmpeg && \
    apt-get clean -y && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .

# 봇은 root 권한이 필요하지 않으므로 일반 사용자로 실행한다.
# yt-dlp 캐시는 이 사용자의 홈 디렉터리에 만들어진다.
RUN useradd --create-home --uid 10001 bot
USER bot

# discord.py는 SIGINT(KeyboardInterrupt)를 받으면 연결을 정리하고 종료한다.
# PID 1로 실행되는 python은 처리기가 없는 SIGTERM을 무시하므로 중지 신호를 바꾼다.
STOPSIGNAL SIGINT

CMD ["python", "-m", "app"]