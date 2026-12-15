# Web crawler ECS Fargate task image.
#
# IMPORTANT: build from the `cdk/containers/` directory so the shared
# `common/` package is in the build context:
#
#   docker build -f crawler/Dockerfile -t kc-crawler cdk/containers
#
# Python 3.15 on Debian 13 with Chromium installed by the pinned playwright
# package (avoids the 250MB Lambda limit; see crawler/README.md). The official
# Playwright image only ships Ubuntu's system Python 3.12, so the browser and its
# system libraries are installed here instead.
FROM python:3.15-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Pull current Debian security fixes so the ECR scan gate (blocks on
# CRITICAL/HIGH) doesn't fail on CVEs patched after the base image was published.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Crawlee defaults to ./storage (i.e. /app/storage), which the non-root pwuser
# cannot create in the root-owned /app. Point it at a writable tmp path.
ENV CRAWLEE_STORAGE_DIR=/tmp/crawlee-storage

# Chromium's sandbox cannot start on Fargate: the namespace sandbox needs
# unprivileged user namespaces or CAP_SYS_ADMIN, the setuid fallback also needs
# CLONE_NEW* namespaces, Fargate only allows adding SYS_PTRACE, and it does not
# support custom seccomp profiles. Removing this makes every launch fail with
# "No usable sandbox". This browser renders untrusted pages, so compensating
# controls are: the non-root pwuser (below), the request-level SSRF guard in
# crawler.py / common/url_safety.py (only public http(s) hosts are fetched),
# and the task security group limiting public egress to 443.
# readonlyRootFilesystem is deferred: it needs a task-definition change, which
# is blocked while KC-Api imports the task-def ARN export (ingestion-stack.ts),
# and Fargate has no tmpfs for the writable /tmp Chromium needs.
ENV CRAWLEE_DISABLE_BROWSER_SANDBOX=true

WORKDIR /app

# Install Python deps first for better layer caching. requirements.txt is the
# fully pinned, hashed lock generated from requirements.in.
COPY crawler/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

# Install the headless Chromium shell matching the pinned playwright package
# plus only Chromium's system libraries (no WebKit/Firefox media stack such as
# ffmpeg or GStreamer). The crawler never runs a headed browser, so the X server
# that --with-deps adds for headed mode (xvfb, xserver-common, xfonts) is purged
# again: it carries unfixed HIGH CVEs on Debian 13. Browsers go to the shared
# PLAYWRIGHT_BROWSERS_PATH so the non-root user can run them. The smoke launch
# fails the build if a library Chromium needs is missing.
#
# Debian 13 ships unfixed HIGH CVEs in expat and libxml2 (marked no-DSA, so no
# stable fix is coming) that the scan gate blocks. expat and the Mesa chain that
# pulls in libxml2 (libgbm1 -> mesa-libgallium -> libllvm) are taken from
# Debian forky, pinned low so nothing else comes from it unasked. This also
# moves glibc to forky's. Trixie's libllvm19 and libxml2 are then unused and
# purged. Python's lxml bundles its own libxml2, so crawler parsing is unaffected.
RUN python -m playwright install --with-deps --only-shell chromium \
    && apt-get purge -y --auto-remove xvfb xserver-common xfonts-utils x11-xkb-utils \
    && printf 'Types: deb\nURIs: http://deb.debian.org/debian\nSuites: forky\nComponents: main\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n' \
         > /etc/apt/sources.list.d/forky.sources \
    && printf 'Package: *\nPin: release n=forky\nPin-Priority: 100\n' > /etc/apt/preferences.d/forky-pin \
    && apt-get update \
    && apt-get install -y --no-install-recommends -t forky libexpat1 libgbm1 mesa-libgallium \
    && rm /etc/apt/sources.list.d/forky.sources /etc/apt/preferences.d/forky-pin \
    && apt-get purge -y --auto-remove libllvm19 libxml2 \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX /ms-playwright \
    && python -c "from playwright.sync_api import sync_playwright as p; pw = p().start(); b = pw.chromium.launch(); b.new_page().set_content('<p>ok</p>'); b.close(); pw.stop()"

# DB_HOST is the RDS Proxy endpoint, not the RDS instance directly. RDS Proxy
# serves an ACM-issued certificate (not an rds-ca-* one), so verify-full must
# check it against the OS trust store, not the RDS CA bundle.
ENV DB_SSL_ROOT_CERT=/etc/ssl/certs/ca-certificates.crt

# App code: shared config package + crawler.
COPY common/ ./common/
COPY crawler/crawler.py ./crawler.py

# Non-root for defense in depth. Chromium needs a writable home directory.
RUN useradd --create-home pwuser
USER pwuser

# The proxy Lambda supplies work via env vars: JOB_ID, SEED_URL, MAX_PAGES,
# WRITE_DB, SEMANTIC, CRAWL_INCLUDE_PATTERNS, CRAWL_EXCLUDE_PATTERNS. DB config (DB_HOST/DB_NAME/DB_USER, DB_AUTH=secret) also via env.
ENTRYPOINT ["python", "crawler.py"]
