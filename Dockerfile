FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RADAR_DATA_DIR=/var/lib/radar
RUN groupadd --system radar && useradd --system --gid radar --no-create-home radar \
    && install -d -m 0700 -o radar -g radar /var/lib/radar
COPY . ./
USER radar
EXPOSE 8766
CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "8766"]
