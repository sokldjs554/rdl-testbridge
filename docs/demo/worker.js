/* The worker loads only same-origin assets produced by the Pages build. */
let runtime;
let bundle;
async function initialize() {
  importScripts("./runtime/pyodide.js");
  runtime = await loadPyodide({indexURL: "./runtime/"});
  runtime.FS.mkdir("/demo");
  const files = ["head.rdl", "base.rdl", "circuits.json", "test_dma_block_size.py",
    "rules.py", "patching.py", "vectors.py", "adapter.py", "model.py"];
  await Promise.all(files.map(async name => {
    const response = await fetch("./" + name);
    if (!response.ok) throw new Error("파일 로드 실패: " + name);
    runtime.FS.writeFile("/demo/" + name, await response.text());
  }));
  runtime.runPython("import sys, json\nsys.path.insert(0, '/demo')\nimport adapter");
  return runtime.runPython("adapter.DEFAULT");
}
self.onmessage = async ({data}) => {
  const {action, id} = data;
  try {
    let value;
    if (action === "init") value = await initialize();
    if (action === "prepare") {
      bundle = null;
      runtime.globals.set("contract_text", data.contract);
      bundle = JSON.parse(runtime.runPython("json.dumps(adapter.prepare(contract_text))"));
      value = bundle;
    }
    if (action === "verify") {
      if (!bundle) throw new Error("먼저 패치를 생성하세요.");
      runtime.globals.set("test_patch", bundle.patch);
      value = JSON.parse(runtime.runPython("json.dumps(adapter.verify(test_patch))"));
    }
    postMessage({id, value});
  } catch (err) {
    const message = String(err.message || err).trim().split("\n").pop().replace(/^ValueError: /, "");
    postMessage({id, error: message});
  }
};
