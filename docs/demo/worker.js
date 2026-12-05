let py;
async function boot() {
  importScripts("./runtime/pyodide.js");
  py = await loadPyodide({ indexURL: "./runtime/" });
  py.FS.mkdir("/demo");
  const files = [
    "head.rdl",
    "base.rdl",
    "circuits.json",
    "test_dma_block_size.py",
    "rules.py",
    "patching.py",
    "vectors.py",
    "adapter.py",
    "model.py",
    "review.py",
    "caliptra.review.json",
    "counter.review.json",
    "pll.review.json",
  ];
  await Promise.all(
    files.map(async (name) => {
      const response = await fetch("./" + name);
      if (!response.ok) throw new Error("읽기 실패 · " + name);
      py.FS.writeFile("/demo/" + name, await response.text());
    }),
  );
  py.runPython(
    "import sys,json\nsys.path.insert(0,'/demo')\nimport review,adapter\nfrom pathlib import Path",
  );
}
function evaluate(code) {
  return JSON.parse(py.runPython("json.dumps(" + code + ")"));
}
self.onmessage = async ({ data: { id, action, args } }) => {
  try {
    if (!py) await boot();
    py.globals.set("request_json", JSON.stringify(args));
    py.runPython("args=json.loads(request_json)");
    let result;
    if (action === "open") {
      py.runPython(`kind=args["kind"]
contents=Path("/demo/"+kind+".review.json").read_text() if kind in ("caliptra","counter","pll") else args["text"]
pack=review.load_case(contents)
builtin=kind=="caliptra"`);
      result = evaluate(
        '{"default":adapter.DEFAULT if builtin else "", "entity":pack["assessment"]["entity"]}',
      );
    } else if (action === "prepare") {
      py.runPython(
        'view=result=None\nview=review.inspect(pack,args["contract"],args["extra"],builtin)',
      );
      result = evaluate("view");
    } else if (action === "verify") {
      py.runPython("result=review.evaluate(pack,view)");
      result = evaluate("result");
    } else if (action === "hold") {
      result = evaluate('review.hold_record(view,args["note"],args["events"])');
    } else if (action === "export") {
      result = evaluate(
        'review.handoff(view,result,args["decision"],args["note"],args["events"],args.get("native"))',
      );
    }
    postMessage({ id, result });
  } catch (err) {
    const raw = String(err.message || err)
      .trim()
      .split("\n")
      .pop();
    postMessage({ id, error: raw.replace(/^\w*Error: /, "") });
  }
};
