FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GAMEHUB_DATA=/data
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --no-create-home gamehub && mkdir /data && chown gamehub /data
COPY manage.py .
COPY hub hub
RUN GAMEHUB_SECRET=build-only-placeholder python manage.py collectstatic --noinput
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn","--bind","0.0.0.0:8000","--workers","2","--threads","1","--access-logfile","/dev/null","hub.wsgi:application"]
