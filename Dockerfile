FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY hotel_app ./hotel_app
COPY scripts/run_report.py ./scripts/run_report.py
COPY db/reports ./db/reports

USER 10001:10001
EXPOSE 5000

CMD ["python", "-m", "flask", "--app", "hotel_app", "run", "--host=0.0.0.0", "--port=5000"]
