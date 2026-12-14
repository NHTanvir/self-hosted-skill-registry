FROM python:3.12-slim

RUN useradd --create-home --uid 10001 registry && mkdir /data && chown registry /data
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

USER registry
VOLUME /data
EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz').status==200 else 1)"
ENTRYPOINT ["skillreg"]
CMD ["serve", "--data", "/data", "--host", "0.0.0.0", "--port", "8080"]
