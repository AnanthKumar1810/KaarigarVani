FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 KV_HOST=0.0.0.0 KV_DB=/data/kaarigar.sqlite3
WORKDIR /app
RUN mkdir -p /data && chown 10001:10001 /data
COPY app.py engine.py store.py voice.py audio_processing.py ./
COPY web/ web/
COPY audio/ audio/
USER 10001:10001
EXPOSE 8765
CMD ["python","app.py"]
