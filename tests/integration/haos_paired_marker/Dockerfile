FROM node:24-bookworm-slim
WORKDIR /opt/witness
RUN install -d -o 1000 -g 1000 -m 0700 /var/lib/marker /run/fixture
COPY beta-witness.mjs marker.mjs serve.mjs ./
USER 1000:1000
RUN node --input-type=module -e 'const {DatabaseSync} = await import("node:sqlite"); const db = new DatabaseSync(":memory:"); db.exec("select 1"); db.close();'
ENTRYPOINT ["node", "/opt/witness/serve.mjs"]
