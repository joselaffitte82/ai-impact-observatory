FROM python:3.12-slim
WORKDIR /opt/aio
COPY . .
RUN apt-get update && apt-get install -y --no-install-recommends cron && rm -rf /var/lib/apt/lists/* \
 && mkdir -p logs && crontab schedule/crontab.txt
CMD ["sh", "-c", "python3 run.py all && cron -f"]
