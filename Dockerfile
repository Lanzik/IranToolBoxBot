FROM python:3.14-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.lock .
RUN python -m pip install --no-cache-dir -r requirements.lock
COPY src/ ./
USER 10001:10001
CMD ["python", "-m", "instabot"]
