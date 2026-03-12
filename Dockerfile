FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY cortex /app/cortex
COPY examples /app/examples

CMD ["python", "-m", "cortex.main", "--profile", "examples/profile.json", "--discussions", "examples/discussions.json", "--top-n", "5"]
