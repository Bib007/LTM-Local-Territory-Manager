FROM node:24-bookworm-slim
WORKDIR /opt/witness
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund \
 && install -d -o 1000 -g 1000 -m 0700 /var/lib/marker /run/fixture
COPY beta-witness.mjs worker.mjs marker.mjs serve.mjs ./
USER 1000:1000
RUN ./node_modules/.bin/workerd --version \
 && node --input-type=module -e 'await import("miniflare")'
ENTRYPOINT ["node", "/opt/witness/serve.mjs"]
