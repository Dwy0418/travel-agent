FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 traveler \
    && mkdir -p logs data \
    && chown traveler:traveler logs data
COPY app.py bg_library.json video_library.json ./
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY travel_agent/*.py ./travel_agent/
COPY travel_agent/assets/*.css travel_agent/assets/*.webp travel_agent/assets/*.otf travel_agent/assets/OFL-NotoCJK.txt ./travel_agent/assets/
COPY travel_agent/assets/routes/*.webp ./travel_agent/assets/routes/
USER traveler
EXPOSE 8501
HEALTHCHECK --interval=20s --timeout=5s --start-period=20s --retries=5 CMD ["python","-c","import urllib.request as u; u.urlopen('http://127.0.0.1:8501/_stcore/health',timeout=4).close()"]
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--server.fileWatcherType=none"]
