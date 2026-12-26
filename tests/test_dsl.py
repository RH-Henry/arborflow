"""Tests for the safe Python-like .flow DSL parser."""

import unittest

from arborflow.dsl import FlowSyntaxError, parse_flow


class TestDSL(unittest.TestCase):
    def test_valid_flow_parses_and_extracts_metadata(self):
        source = """
x = input("topic", "demo")
for i in range(2):
    out = call("3d/blender/1.modeling", topic=x)
    ok = check("3d/blender/2.topology", criteria="clean", out=out)
    if ok.ok:
        break
a, b = parallel(call("3d/blender/3.materials"), call("3d/blender/4.lights"))
if gate("Proceed?"):
    log(f"Done {x}")
"""
        insp = parse_flow(source)
        self.assertEqual(len(insp.skill_refs), 4)
        self.assertTrue(insp.has_parallel)
        self.assertEqual(len(insp.gates), 1)
        self.assertIn("x", insp.variables)
        self.assertIn("out", insp.variables)

    def test_disallows_import(self):
        with self.assertRaises(FlowSyntaxError):
            parse_flow("import os\n")

    def test_disallows_dunder_attribute(self):
        with self.assertRaises(FlowSyntaxError):
            parse_flow("x = 1\ny = x.__class__\n")

    def test_disallows_unknown_function(self):
        with self.assertRaises(FlowSyntaxError):
            parse_flow('eval("1+1")\n')

    def test_detects_unbounded_while_true(self):
        insp = parse_flow('while True:\n    log("hi")\n')
        self.assertEqual(insp.while_loops, [(1, False)])

    def test_allows_bounded_while_with_break(self):
        insp = parse_flow('while True:\n    break\n')
        self.assertEqual(insp.while_loops, [(1, True)])


if __name__ == "__main__":
    unittest.main()
