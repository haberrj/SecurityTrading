ARG PYTHON_IMAGE=python:3.12-alpine
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock .
RUN if [ -f /etc/alpine-release ]; then \
        apk upgrade --no-cache && apk add --no-cache libstdc++ tzdata && adduser -D -u 1000 researcher; \
    else \
        useradd --uid 1000 --create-home researcher; \
    fi \
    && pip install --no-cache-dir --only-binary=:all: -r requirements.lock \
    && pip check \
    && mkdir /app/data && chown researcher /app/data
COPY research/ research/
COPY Stocks/intrinsic_value.py Stocks/intrinsic_value.py
COPY web/ web/
USER researcher
RUN python -c "from research.jobs import calendar; from research.app import create_app; import celery, redis; calendar()"
VOLUME /app/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=4)"
CMD ["python", "-m", "uvicorn", "research.app:create_app", "--factory", "--no-access-log", "--host", "0.0.0.0", "--port", "8000"]
