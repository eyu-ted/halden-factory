# The harness as one image (design rule 7: one image everywhere). Its entrypoint serves the front door on
# $PORT; the product apps it builds run as processes inside the same container (no Docker-in-Docker).
#
#   docker build --platform linux/amd64 -t halden-factory .
#   docker run --rm -p 8080:8080 -e SIMHOURS_SIGNING_SECRET=... halden-factory
#
# Nothing secret is baked in: keys and the registration secret come from the environment at run time.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    FACTORY_PIPELINE=full

# git: product repos and their commits; tini: passes signals on and reaps the app processes the harness starts
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pytest.ini ./
COPY factory/ factory/
COPY checks/ checks/
COPY product_template/ product_template/
COPY scripts/ scripts/
COPY tests/ tests/

# run as a plain user, never root
RUN useradd --create-home --uid 10001 factory \
    && mkdir -p /app/data /app/workspace /app/ledger /app/conversations /app/deliveries \
    && chown -R factory:factory /app
USER factory

EXPOSE 8080
ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "factory"]
