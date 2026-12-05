import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

/** The local mirror of the cover store, used when no cover server is given. */
export const LOCAL_COVERS = fileURLToPath(new URL('../covers/', import.meta.url));

export interface CoverServer {
  url: string;
  close(): Promise<void>;
}

/** Serves the PNG files in `dir` over HTTP on a free local port. */
export async function startCoverServer(dir: string = LOCAL_COVERS): Promise<CoverServer> {
  const server = createServer(async (req, res) => {
    const name = decodeURIComponent(new URL(req.url ?? '/', 'http://localhost').pathname).slice(1);
    if (!/^[\w.-]+\.png$/.test(name)) {
      res.writeHead(404).end();
      return;
    }
    try {
      const data = await readFile(join(dir, name));
      res.writeHead(200, { 'content-type': 'image/png', 'content-length': data.length }).end(data);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}/`,
    close: () =>
      new Promise<void>((resolve) => {
        server.closeAllConnections();
        server.close(() => resolve());
      }),
  };
}
