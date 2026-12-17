# Test image for one Lambda: that Lambda's own pinned requirements, plus the
# test tools. Build context is the repo root; REQS is the Lambda's
# requirements file relative to it.
FROM python:3.11-slim
ARG REQS
# NODE=1 adds Node.js, for the end-to-end test that runs the site's download code.
ARG NODE=0
RUN if [ "$NODE" = "1" ]; then apt-get update && apt-get install -y --no-install-recommends nodejs \
      && rm -rf /var/lib/apt/lists/*; fi
COPY ${REQS} /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip install --no-cache-dir pytest==8.3.4 pytest-cov==6.0.0 "moto[s3,sqs,dynamodb,secretsmanager,cognitoidp]==5.0.26"
WORKDIR /repo
