FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir . \
 && useradd -r -u 10001 opd && mkdir /data && chown opd /data
USER opd
ENV HOST=0.0.0.0 PORT=8000 OPD_JOURNAL=/data/journal.cmd
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:%s/healthz'%os.environ.get('PORT','8000'))"
CMD ["opd-web"]
