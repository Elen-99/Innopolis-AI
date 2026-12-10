FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && install -d -o 10001 -g 10001 /app/instance

COPY app.py risk_data.py risk_explanation.py ./
COPY data/ data/
COPY templates/ templates/
COPY static/ static/

USER 10001:10001
EXPOSE 8767

CMD ["python", "-m", "flask", "--app", "app", "run", "--host", "0.0.0.0", "--port", "8767"]
