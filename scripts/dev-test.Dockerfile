ARG BASE=super-claude:latest
FROM ${BASE}
USER root
WORKDIR /root/app/projects/AISC
COPY pyproject.toml ./
RUN python3 -m venv .venv && .venv/bin/python -c 'import subprocess,tomllib; p=tomllib.load(open("pyproject.toml","rb"))["project"]; subprocess.check_call([".venv/bin/pip","install",*p["dependencies"],*p["optional-dependencies"]["dev"]])'
COPY package*.json workbench/
RUN npm install --prefix /opt/dev-node --registry=https://registry.npmjs.org node@22
ENV PATH="/opt/dev-node/node_modules/node/bin:/root/app/projects/AISC/.venv/bin:${PATH}" PYTHONPATH=/root/app/projects/AISC/src
RUN cd workbench && npm ci --registry=https://registry.npmjs.org --no-audit --no-fund
ARG CLAUDE_VERSION
RUN npm install --prefix /opt/test-cli --registry=https://registry.npmjs.org --no-audit --no-fund "@anthropic-ai/claude-code@${CLAUDE_VERSION}" && /opt/test-cli/node_modules/.bin/claude --version | grep -F "${CLAUDE_VERSION} "
RUN python -c 'import subprocess,tomllib; deps=tomllib.load(open("pyproject.toml","rb"))["build-system"]["requires"]; subprocess.check_call(["python","-m","pip","download","--dest","/opt/build-wheels",*deps,"wheel"])'
ENV PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/build-wheels
ARG CODEX_VERSION
RUN npm install --prefix /opt/test-codex --registry=https://registry.npmjs.org --no-audit --no-fund "@openai/codex@${CODEX_VERSION}" && /opt/test-codex/node_modules/.bin/codex --version | grep -Fx "codex-cli ${CODEX_VERSION}"
ENTRYPOINT ["bash","-ec"]
