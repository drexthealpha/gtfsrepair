# The Agent37 template: npx agent37 templates build . --name gtfsrepair --default-port 8080
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jdk-headless curl \
  && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src src
COPY rules rules
COPY prompts prompts
COPY tools/verify_certificate.py tools/verify_certificate.py
# web/ holds the built pages (npm run build, from ui/), committed, so no node stage is needed.
COPY web web
RUN pip install --no-cache-dir -e . \
  && mkdir -p /opt/validator \
  && curl -fsSL -o /opt/validator/cli.jar https://github.com/MobilityData/gtfs-validator/releases/download/v9.0.0/gtfs-validator-9.0.0-cli.jar \
  && echo "80aaf4d745058c77e67307565048a40d42c521a55887f2c8f197481af3e14350  /opt/validator/cli.jar" | sha256sum -c   && python -c "from pathlib import Path; from gtfsrepair.validator.warm import server_jar; assert server_jar(Path('/opt/validator/cli.jar'))"
ARG GTFSREPAIR_COMMIT=dev
ENV GTFSREPAIR_COMMIT=$GTFSREPAIR_COMMIT \
    GTFSREPAIR_JAR=/opt/validator/cli.jar \
    GTFSREPAIR_DATA=/home/node/data \
    PYTHONUNBUFFERED=1 PORT=8080
EXPOSE 8080
HEALTHCHECK CMD curl -fs http://127.0.0.1:8080/health/liveliness || exit 1
CMD ["python", "-m", "gtfsrepair.api.app"]
