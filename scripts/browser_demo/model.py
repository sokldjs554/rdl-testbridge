"""Evaluate a topologically sorted single-bit Yosys gate netlist."""
from operator import and_, or_, xor, not_

GATES = {"$_AND_": and_, "$_OR_": or_, "$_XOR_": xor, "$_NOT_": not_}


def measure(netlist, value):
    wires = {"0": False, "1": True}
    for bit, wire in enumerate(netlist["inputs"]):
        wires[wire] = bool(value & (1 << bit))
    for op, output, inputs in netlist["gates"]:
        wires[output] = GATES[op](*(wires[pin] for pin in inputs))
    return bool(wires[netlist["accepted"]])
