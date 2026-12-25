FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 IN_DOCKER=1 PLANNER_DB=/data/planner.db
WORKDIR /app

# Installed before the code is copied, so a code change does not install everything again.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The app runs without admin rights and can only write to /data.
RUN useradd --create-home planner && mkdir /data && chown planner /data
USER planner
VOLUME /data

EXPOSE 8000
HEALTHCHECK --interval=30s --start-period=20s --start-interval=2s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
