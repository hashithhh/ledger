# One image, entrypoints: api | worker | migrate | admin | cli | demo  (see src/ledger/entrypoint.py)
# Base tag verified by `docker pull` on 2026-09-30.
# Stage 1: the review queue (the only UI, vault 3.5). Tag verified by `docker pull` on 2026-09-30.
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Pinned server dependencies exported from uv.lock (`uv export --extra server`).
COPY requirements/server.txt requirements/server.txt
RUN pip install --no-cache-dir -r requirements/server.txt

COPY pyproject.toml README.md LICENSE alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY workloads/synthetic-helpdesk.json ./workloads/
COPY --from=web /web/dist ./web/dist
RUN pip install --no-cache-dir --no-deps . \
 && useradd --create-home --uid 10001 ledger
USER ledger

EXPOSE 8080
ENTRYPOINT ["ledger-entrypoint"]
CMD ["api"]
