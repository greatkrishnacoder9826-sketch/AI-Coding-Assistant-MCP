FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=7860

RUN useradd -m -u 1000 user
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir . && chown -R user:user /app

USER user
EXPOSE 7860

CMD ["uvicorn", "ai_coding_assistant_mcp.web_app:create_app", "--factory", "--host", "0.0.0.0", "--port", "7860"]
