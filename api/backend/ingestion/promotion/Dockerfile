FROM --platform=$BUILDPLATFORM python:3.11-slim

USER root


COPY requirements.txt .
# Prebuilt wheels (GEOS/GDAL/PROJ/libpq ship inside them), so no compilers needed.
# --prefer-binary, not --only-binary: awslambdaric 2.0.8 pins simplejson 3.17.2,
# which has no wheel and installs as pure Python.
RUN pip install --no-cache-dir --prefer-binary -r requirements.txt

COPY app/ /app/

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "awslambdaric", "app.main.lambda_handler"]
