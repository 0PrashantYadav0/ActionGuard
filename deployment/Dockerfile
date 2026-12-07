# Reference deployment image: the gateway, the test payments service and the agent all run from it.
# Policy, principals, the workspace and gateway data are mounted at run time, never baked in.
FROM python:3.12-slim
COPY pyproject.toml README.md /src/
COPY actionguard /src/actionguard
RUN pip install --no-cache-dir --root-user-action=ignore /src && rm -rf /src \
    && useradd --system --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin actionguard \
    && install -d -o actionguard -g actionguard -m 700 /var/lib/actionguard
USER actionguard
EXPOSE 8700
