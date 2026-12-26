FROM python:3.12-slim
WORKDIR /app
COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt && useradd --system --uid 10001 beacon
COPY run.py .
COPY beacon/ beacon/
COPY web/ web/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BEACON_CONTAINER=1
USER 10001
EXPOSE 8787
CMD ["python","run.py"]
