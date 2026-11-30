FROM python:3.13-slim AS build
WORKDIR /src
COPY . .
RUN python -m pip wheel --no-deps --wheel-dir /wheel .

FROM python:3.13-slim
COPY --from=build /wheel /wheel
RUN python -m pip install --no-deps /wheel/*.whl && rm -r /wheel
ENV HOST=0.0.0.0 STUDY_WEB_ROOT=/data/workspaces STUDY_WEB_REQUESTS_PER_MINUTE=120 PYTHONUNBUFFERED=1
EXPOSE 8770
CMD ["study-path-http"]
