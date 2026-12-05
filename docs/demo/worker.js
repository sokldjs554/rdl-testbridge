let py;
async function boot() {
  importScripts("./runtime/pyodide.js");
  py = await loadPyodide({ indexURL: "./runtime/" });
  py.FS.mkdir("/demo");
  py.FS.mkdir("/demo/corpus");
  const files = [
    "policy.py","fifo.py","fifo.json","session.py","retrieval.py",
    "corpus/boundary.md","corpus/ordering.md","corpus/reset.md",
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
    "import sys,json\nsys.path.insert(0,'/demo')\nimport review,adapter,session\nw=session.Session()\nfrom pathlib import Path",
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
    if (action === "new_case") {
      py.runPython("w.events.clear(); w.run={}; w.manifest=None");
      result = true;
    } else if (action === "native_error") {
      py.runPython('w.finish("Native adapter error")');
      result = evaluate("w.run");
    } else if (action === "audit") {
      result = evaluate("w.events");
    } else if (action === "gate") {
      if (args.action === "dry_run") {
        py.runPython(`if "suite" not in w.manifest and w.run["status"]=="proposed":
    import ast,patching
    original=pack["consumer_source"]
    _,ids=patching._inspect(view["file"],original,ast.parse(original),view["patch"])
    if not ids or review.digest(view["patch"])!=view["sha"]:
        raise ValueError("Patch preimage or test IDs differ")
    w.manifest["dry_run_checks"]={"patch_applicable":True,"test_ids":ids}
elif w.run["status"]=="proposed":
    if not all(len(step)==4 for step in w.manifest["steps"]):
        raise ValueError("Invalid FIFO stimulus")
    w.manifest["dry_run_checks"]={"clock_steps":len(w.manifest["steps"])}`);
      }
      result = evaluate('w.gate(args["action"],args["actor"],args.get("digest"))');
    } else if (action === "fifo_plan") {
      result = evaluate('w.fifo_plan(args["request"],args["variant"])');
    } else if (action === "open") {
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
      py.runPython(`manifest={"inputs":view["inputs"],"asset":session.sha(adapter.NETS) if builtin else pack.get("measurement_sha256"),"tool":view["mode"],"patch":view.get("sha"),"extra":args["extra"],"target":view["file"]}
state=w.plan(manifest,bool(view.get("patch")))`);
      result = evaluate('dict(view,state=state)');
    } else if (action === "verify") {
      py.runPython('w.gate("execute",args["actor"],args["digest"])');
      try {
        py.runPython('result=w.fifo_result() if "suite" in w.manifest else review.evaluate(pack,view)');
        py.runPython('w.finish()');
      } catch (error) {
        py.runPython('w.finish("Evaluation failed")');
        throw error;
      }
      result = evaluate("dict(result,state=w.run)");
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
