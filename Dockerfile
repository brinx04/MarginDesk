FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn==27.0.1

COPY app app
COPY database database
COPY scripts scripts
COPY run.py .

RUN useradd --system --no-create-home margindesk
USER margindesk

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# One process with threads: rate limits and /health counters live in memory.
# /dev/shm keeps gunicorn's heartbeat file off the read-only file system.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "16", \
     "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-", "run:app"]
