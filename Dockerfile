# syntax=docker/dockerfile:1
FROM python:3.13.18-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Test stage: runs the whole suite. If a test fails, the image does not build.
FROM base AS test
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY manage.py pytest.ini ./
COPY fridge ./fridge
COPY board ./board
COPY tests ./tests
RUN FRIDGE_DEBUG=1 FRIDGE_DATA_DIR=/tmp/fridge-test-data python -m pytest -q \
    && mkdir -p /marker && touch /marker/tests-passed

# Final stage: runtime packages only.
FROM base AS final
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY manage.py ./
COPY fridge ./fridge
COPY board ./board
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
# Ties this stage to the test stage: without the marker the build fails.
COPY --from=test /marker/tests-passed /app/.tests-passed

# collectstatic at build time, so the running container never writes to the image.
RUN FRIDGE_DEBUG=1 python manage.py collectstatic --noinput

# UID/GID 568 is TrueNAS SCALE's "apps" user, so a host-path dataset owned by apps works.
RUN groupadd --gid 568 apps \
    && useradd --uid 568 --gid 568 --no-create-home --shell /usr/sbin/nologin apps \
    && mkdir /data \
    && chown 568:568 /data
USER 568:568
ENV FRIDGE_DATA_DIR=/data
VOLUME /data
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["web"]
