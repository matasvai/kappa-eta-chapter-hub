// One dedicated worker per visit. Only application code and fictional fixtures
// are fetched. Inputs and responses cross the MessagePort, never the network.
const assets = new URL("tryout-runtime/0.29.3/", self.location.href);

async function prepare() {
  importScripts(new URL("pyodide.js", assets).href);
  const [py, bundle] = await Promise.all([
    loadPyodide({
      indexURL: assets.href,
      packages: ["sqlite3", "markupsafe", "tzdata", "ssl", "hashlib"],
    }),
    fetch(new URL("../workspace.zip", assets), {credentials:"omit", cache:"no-cache"}).then(response => {
      if (!response.ok) throw new Error("The test workspace did not load.");
      return response.arrayBuffer();
    }),
  ]);
  py.unpackArchive(bundle, "zip", {extractDir:"/bundle"});
  py.runPython('import sys\nsys.path[:0] = ["/bundle/hub", "/bundle/vendor"]\nfrom tryout.guest import start');
  return py.globals.get("start");
}

const initialized = prepare();
initialized.then(
  () => self.postMessage({ready:true}),
  () => self.postMessage({unavailable:true}),
);
let dispatch;

self.onmessage = async ({data}) => {
  try {
    const start = await initialized;
    if (data.start && !dispatch) {
      dispatch = start(data.name, data.nonce, self.location.origin);
      self.postMessage({id:data.id, packet:{started:true}});
    } else {
      const packet = JSON.parse(dispatch(JSON.stringify(data.request)));
      self.postMessage({id:data.id, packet});
    }
  } catch {
    self.postMessage({id:data.id, failed:true});
  }
};
