# syntax=docker/dockerfile:1
FROM ubuntu:24.04

# Optional: Zusätzliches CA-Zertifikat (z. B. Firmen-Proxy) nur für den Build:
#   docker build --secret id=ca,src=/pfad/ca.crt ...
# Ohne das Secret wird nur der Systemspeicher verwendet. Nichts davon landet im Image.
ENV DEBIAN_FRONTEND=noninteractive
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -s /run/secrets/ca ]; then \
      printf 'Acquire::https::CAInfo "/run/secrets/ca";\n' > /etc/apt/apt.conf.d/99build-ca; \
      sed -i 's#http://#https://#g' /etc/apt/sources.list.d/ubuntu.sources; fi \
 && apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv openjdk-21-jre-headless ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/99build-ca

# Mustang-Validator (veraPDF für PDF/A + Schematron EN 16931/Factur-X/XRechnung), Prüfsumme fest
ARG MUSTANG_VERSION=2.27.0
ARG MUSTANG_SHA1=c2c880c6dc509062366e8e461684dd8a6b24a14b
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    mkdir -p /opt/validator \
 && CA=""; if [ -s /run/secrets/ca ]; then CA="--cacert /run/secrets/ca"; fi \
 && curl -fsSL $CA -o /opt/validator/mustang-cli.jar \
    "https://repo1.maven.org/maven2/org/mustangproject/Mustang-CLI/${MUSTANG_VERSION}/Mustang-CLI-${MUSTANG_VERSION}.jar" \
 && echo "${MUSTANG_SHA1}  /opt/validator/mustang-cli.jar" | sha1sum -c -

WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    python3 -m venv /opt/venv \
 && CERT=""; if [ -s /run/secrets/ca ]; then CERT="--cert /run/secrets/ca"; fi \
 && /opt/venv/bin/pip install --no-cache-dir $CERT -r requirements.txt
COPY pdf_zu_erechnung.py validierung.py app.py ./
COPY static ./static
COPY ressourcen ./ressourcen

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin erechnung
USER erechnung

ENV PATH=/opt/venv/bin:$PATH \
    ERECHNUNG_MUSTANG_JAR=/opt/validator/mustang-cli.jar \
    ERECHNUNG_VALIDIERUNG=pflicht \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8501/api/status')"
# Kein Access-Log: Gunicorn protokolliert nur Fehler, die App keine Rechnungsinhalte.
CMD ["gunicorn", "--bind", "0.0.0.0:8501", "--workers", "2", "--timeout", "300", \
     "--limit-request-line", "4096", "--worker-tmp-dir", "/dev/shm", "app:application"]
