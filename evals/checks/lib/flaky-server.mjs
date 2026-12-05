import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

/**
 * Serves PNG covers from `dir`. The first `failFirst` requests for each path have their
 * connection dropped before any response (a network error to the client); later ones succeed.
 * failFirst = Infinity fails every request.
 */
export async function startFlakyServer(dir, failFirst) {
  const attempts = new Map();
  const server = createServer(async (req, res) => {
    const path = new URL(req.url ?? '/', 'http://x').pathname;
    const n = (attempts.get(path) ?? 0) + 1;
    attempts.set(path, n);
    if (n <= failFirst) {
      req.socket.destroy();
      return;
    }
    try {
      const data = await readFile(join(dir, decodeURIComponent(path.slice(1))));
      res.writeHead(200, { 'content-type': 'image/png', 'content-length': data.length }).end(data);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  return {
    url: `http://127.0.0.1:${server.address().port}/`,
    attempts,
    close: () => new Promise((r) => { server.closeAllConnections(); server.close(() => r()); }),
  };
}
