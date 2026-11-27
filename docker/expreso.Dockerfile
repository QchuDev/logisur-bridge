# The Expreso Andino test API of the challenge kit, unchanged.
# The kit binds to 127.0.0.1, which other containers cannot reach, so its request
# handler is served on 0.0.0.0 instead. expreso_api.py itself is not modified.
FROM python:3.12-slim

WORKDIR /kit
COPY docs/consigna/caso-expreso-kit/expreso_api.py .

EXPOSE 9000
CMD ["python", "-c", "from http.server import ThreadingHTTPServer; import expreso_api as kit; print('Expreso Andino test API on :9000', flush=True); ThreadingHTTPServer(('0.0.0.0', 9000), kit.H).serve_forever()"]
