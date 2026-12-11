/* The same Flask views and SQLite rules run locally inside this dedicated worker. */
const runtimeURL = new URL("runtime/", self.location.href);
const storeName = "chapter-state";
const dbPath = "/state/chapter.sqlite";
const keyPath = "/state/session.key";

function openStore() {
  return new Promise((resolve, reject) => {
    const id = "chapter-hub:" + new URL(".", self.location.href).pathname;
    const request = indexedDB.open(id, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(storeName);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

// A read/write transaction serializes tabs. It includes the entire synchronous
// WSGI request, so a later writer always sees a committed SQLite image.
function transact(database, apply) {
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(storeName, "readwrite");
    const store = transaction.objectStore(storeName);
    const read = store.get("demo");
    let result, failure;
    read.onsuccess = () => {
      try {
        result = apply(read.result, store);
      } catch (error) {
        failure = error;
        transaction.abort();
      }
    };
    transaction.oncomplete = () => resolve(result);
    transaction.onabort = () => reject(failure || transaction.error || new Error("Saving the demo was interrupted."));
    transaction.onerror = () => reject(transaction.error);
  });
}

const pythonBridge = `
from base64 import b64encode
import json
import sys
from http.cookies import SimpleCookie

sys.path[:0] = ["/bundle/hub", "/bundle/vendor"]
from app import app, DATA
from seed_demo import seed

seed(DATA / "chapter.sqlite")
client = app.test_client(use_cookies=False)

def dispatch(method, path, body, cookie):
    response = client.open(
        path, method=method, base_url="https://chapter.invalid",
        data=body.encode("utf-8"), content_type="application/x-www-form-urlencoded",
        headers={"Cookie": cookie},
    )
    for value in response.headers.getlist("Set-Cookie"):
        parsed = SimpleCookie(value)
        if "session" in parsed:
            cookie = "session=" + parsed["session"].value
    headers = {key.lower(): value for key, value in response.headers if key.lower() != "set-cookie"}
    return json.dumps({
        "status": response.status_code,
        "headers": headers,
        "location": response.headers.get("Location"),
        "contentType": response.content_type,
        "body": (b64encode(response.get_data()).decode("ascii")
                 if response.mimetype == "application/pdf" else response.get_data(as_text=True)),
        "cookie": cookie,
    })
`;

async function start() {
  self.postMessage({ type: "status", message: "Opening the chapter demo…" });
  importScripts(new URL("pyodide.js", runtimeURL).href);
  const [py, database, bundle] = await Promise.all([
    loadPyodide({
      indexURL: runtimeURL.href,
      env: { HUB_DATA: "/state" },
      packages: ["sqlite3", "markupsafe", "tzdata", "ssl", "hashlib"],
    }),
    openStore(),
    fetch(new URL("application.zip", runtimeURL), { cache: "no-cache" }).then(response => {
      if (!response.ok) throw new Error("Could not load the chapter application.");
      return response.arrayBuffer();
    }),
  ]);
  py.unpackArchive(bundle, "zip", { extractDir: "/bundle" });
  py.FS.mkdirTree("/state");
  await transact(database, (snapshot, store) => {
    if (snapshot) {
      py.FS.writeFile(keyPath, snapshot.key);
      py.FS.writeFile(dbPath, snapshot.ledger);
    }
    py.runPython(pythonBridge);
    store.put({
      key: py.FS.readFile(keyPath),
      ledger: py.FS.readFile(dbPath),
      cookie: snapshot?.cookie || "",
    }, "demo");
  });
  const dispatch = py.globals.get("dispatch");
  return { py, database, dispatch };
}

const initialized = start();
initialized.then(() => self.postMessage({ type: "ready" }), error => {
  self.postMessage({ type: "error", error: String(error) });
});

self.onmessage = async ({ data }) => {
  const { id, method, path } = data;
  try {
    if (!["GET", "POST"].includes(method) || typeof path !== "string" ||
        !path.startsWith("/") || path.startsWith("//")) {
      throw new Error("Invalid chapter page request.");
    }
    const { py, database, dispatch } = await initialized;
    const result = await transact(database, (snapshot, store) => {
      if (!snapshot) throw new Error("The demo was cleared. Reload to start again.");
      py.FS.writeFile(dbPath, snapshot.ledger);
      const body = data.body || new URLSearchParams(data.fields || []).toString();
      const result = JSON.parse(dispatch(method, path, body, snapshot.cookie));
      const { cookie, ...response } = result;
      if (method === "POST" || cookie !== snapshot.cookie) {
        store.put({ key: snapshot.key, ledger: py.FS.readFile(dbPath), cookie }, "demo");
      }
      return response;
    });
    self.postMessage({ id, ...result });
  } catch (error) {
    self.postMessage({ id, error: String(error) });
  }
};
