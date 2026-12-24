FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY app app
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn","--bind=0.0.0.0:8000","--workers=2","--threads=3","--timeout=90","app:create_app()"]
