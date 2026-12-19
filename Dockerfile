FROM python:3.10-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install CPU-only torch in a separate layer BEFORE copying requirements.
# Later changes to requirements.txt will not invalidate this heavyweight layer.
# PyPI is enabled for dependencies missing from the PyTorch package index.
RUN python -m pip install --timeout 300 --retries 5 \
    "torch==2.14.1+cpu" \
    --index-url https://download.pytorch.org/whl/cpu \
    --extra-index-url https://pypi.org/simple

COPY requirements.txt .

RUN python -m pip install --timeout 300 --retries 5 \
    --no-cache-dir -r requirements.txt \
    && python -m pip check

ENV HF_HOME=/app/data/huggingface

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
