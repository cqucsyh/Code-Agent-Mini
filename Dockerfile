FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./

ENV PYTHONUNBUFFERED=1
ENV RATE_LIMITER_URL=http://cpp-rate-limiter:8081

EXPOSE 5000

CMD ["python", "app.py"]
