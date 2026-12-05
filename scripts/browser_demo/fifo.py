"""Evaluate synchronous gates on rising edges and compare with a queue scoreboard."""
import operator

OPS = {"$_AND_": operator.and_, "$_OR_": operator.or_, "$_XOR_": operator.xor,
       "$_NOT_": operator.not_, "$_MUX_": lambda a, b, select: b if select else a}


def compile_design(module):
    ports = {name: item["bits"] for name, item in module["ports"].items()}
    known = {"0", "1", *(bit for p in module["ports"].values() if p["direction"] == "input" for bit in p["bits"])}
    regs, todo, gates = [], [], []
    for c in module["cells"].values():
        kind = c["type"]
        pin = {k: v[0] for k, v in c["connections"].items()}
        if kind == "$_DFF_P_":
            if pin["C"] != ports["clk"][0]:
                raise ValueError("Unexpected clock")
            regs.append([pin["Q"], pin["D"]])
            known.add(pin["Q"])
        else:
            if kind not in OPS:
                raise ValueError(f"Unsupported cell {kind}")
            todo.append([kind, pin["Y"], [pin[k] for k in ("A", "B", "S") if k in pin]])
    while todo:
        ready = [g for g in todo if known.issuperset(g[2])]
        if not ready:
            raise ValueError("Unresolved FIFO netlist")
        for g in ready:
            todo.remove(g)
            gates.append(g)
            known.add(g[1])
    return {"ports": ports, "registers": regs, "gates": gates}


def evaluate(net, steps):
    ports = net["ports"]
    wires = {"0": 0, "1": 1, **{q: 0 for q, _ in net["registers"]}}
    def settle():
        for op, out, args in net["gates"]:
            wires[out] = OPS[op](*(wires[pin] for pin in args))
    queue, rows, last = [], [], 0
    for index, (rst, push, pop, din) in enumerate(steps, start=1):
        for port, value in zip(("clk", "rst", "push", "pop", "din"), (0, rst, push, pop, din)):
            for i, pin in enumerate(ports[port]):
                wires[pin] = (value >> i) & 1
        settle()
        wires.update({q: wires[d] for q, d in net["registers"]})
        settle()
        if rst:
            queue, last = [], 0
        else:
            if pop and queue:
                last = queue.pop(0)
            if push and len(queue) < 4:
                queue.append(din)
        expected = [len(queue), int(not queue), int(len(queue) == 4), last]
        actual = [sum(int(wires[p]) << i for i, p in enumerate(ports[k]))
                  for k in ("count", "empty", "full", "dout")]
        rows.append({"step": index, "stimulus": [rst, push, pop, din],
                     "expected": expected, "actual": actual, "passed": actual == expected})
    return rows
