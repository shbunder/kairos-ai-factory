# The Kairos hub as an image, for `make deploy-dev` and `make deploy-prod` (scripts/deploy.py). The runner is not
# in it: it stays a service on the machine, with the Claude sign-in and the project folders.
#
# Built from a clone at one commit (the deploy makes it), so the build sees .git: hatch reads the version from it
# (build_version.py), and the image says the commit at /api/health. The packages are the versions uv.lock names.

FROM python:3.12-slim AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.2
ENV UV_PROJECT_ENVIRONMENT=/opt/kairos UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /src
COPY . .
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim
COPY --from=build /opt/kairos /opt/kairos
ENV PATH=/opt/kairos/bin:$PATH KAIROS_DATA=/data PYTHONUNBUFFERED=1
EXPOSE 7450
ENTRYPOINT ["kairos"]
CMD ["hub", "--host", "0.0.0.0", "--port", "7450"]
