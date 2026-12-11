# Slim image: every dependency is a prebuilt wheel (GDAL/GEOS/PROJ ship inside
# the pyogrio/shapely/pyproj wheels), so no compilers or -dev packages.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY ./app ./app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "awslambdaric"]
CMD ["app.main.lambda_handler"]
