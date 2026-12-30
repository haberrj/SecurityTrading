FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home researcher && mkdir /app/data && chown researcher /app/data
COPY research/ research/
COPY Stocks/intrinsic_value.py Stocks/intrinsic_value.py
COPY web/ web/
USER researcher
VOLUME /app/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=4)"
CMD ["python", "-m", "uvicorn", "research.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
