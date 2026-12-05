FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
WORKDIR /src
COPY . .
RUN python -m pip wheel --no-deps --wheel-dir /wheel .

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN apt-get update \
    && apt-get install -y --only-upgrade libssl3t64 openssl openssl-provider-legacy \
    && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /wheel /wheel
RUN python -m pip install --no-deps /wheel/*.whl && rm -r /wheel
ENV HOST=0.0.0.0 STUDY_WEB_ROOT=/data/workspaces STUDY_WEB_REQUESTS_PER_MINUTE=120 PYTHONUNBUFFERED=1
ENV STUDY_AUTH_MODE=accounts STUDY_AUTH_DB=/data/auth/accounts.db STUDY_AUTH_IMPORT_LEGACY=1
ENV STUDY_AUTH_UPGRADE_BACKUPS=/data/backups
COPY deploy/container-entrypoint.py /usr/local/bin/study-container-entrypoint.py
ENV STUDY_WEB_MAX_CONNECTIONS=96 STUDY_WEB_PREAUTH_PER_MINUTE=600 STUDY_WEB_CHECK_STORAGE=1
ENTRYPOINT ["python", "/usr/local/bin/study-container-entrypoint.py"]
EXPOSE 8770
CMD ["study-path-http"]
