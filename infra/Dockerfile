# One image for every Lambda function. Each function starts a different command,
# see src/support_platform/app/lambdas.py. The search models are baked in, because
# together with the libraries they are too big for a zip file (250 MB).
FROM public.ecr.aws/lambda/python:3.13 AS build
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /bin/
# Some packages are big: give a slow internet connection two minutes per try
ENV UV_HTTP_TIMEOUT=120
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv export --frozen --no-dev --no-emit-project --extra aws --extra local-search -o /requirements.txt >/dev/null \
 && uv pip install --system --target /deps -r /requirements.txt
RUN PYTHONPATH=/deps python -c "\
from fastembed import TextEmbedding; \
from fastembed.rerank.cross_encoder import TextCrossEncoder; \
TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models'); \
TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2', cache_dir='/models')"

FROM public.ecr.aws/lambda/python:3.13
COPY --from=build /deps /var/task
COPY --from=build /models /opt/models
COPY src /var/task/src
COPY servers/courier_server.py /var/task/servers/
COPY data/shops /var/task/data/shops
COPY data/tau2/db.json /var/task/data/tau2/db.json
ENV PYTHONPATH=/var/task/src SEARCH_MODELS=fastembed SEARCH_CACHE_DIR=/opt/models HF_HUB_OFFLINE=1
CMD ["support_platform.app.lambdas.api"]
