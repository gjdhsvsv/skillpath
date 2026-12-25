"""Sandbox security and grading checks. Temporary directories only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

import item_generators as ig
import sandbox


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.item = ig.generate('range_stop_pos', 0, scaffold='L3')

    def run_code(self, code, **kw):
        return sandbox.run_item(self.item, code, **kw)

    def test_normal_solution_passes(self):
        result = self.run_code(self.item['solution'])
        self.assertEqual(result.status, 'pass')
        self.assertTrue(all(t['passed'] for t in result.tests))

    def test_wrong_answer_is_reported(self):
        code = 'def range_list(start, stop):\n    return list(range(start, stop + 1))\n'
        result = self.run_code(code)
        self.assertEqual(result.status, 'wrong_answer')
        graded = sandbox.grade_code(self.item, result)
        self.assertFalse(graded['correct'])
        self.assertEqual(graded['error_tag'], 'range_stop_included')
        self.assertTrue(graded['explanation'])

    def test_syntax_error(self):
        self.assertEqual(self.run_code('def range_list(start, stop:\n    pass').status, 'syntax_error')

    def test_runtime_error(self):
        self.assertEqual(self.run_code('def range_list(start, stop):\n    return 1/0\n').status, 'runtime_error')

    def test_timeout_on_infinite_loop(self):
        result = self.run_code('def range_list(start, stop):\n    while True:\n        pass\n', timeout=0.5)
        self.assertEqual(result.status, 'timeout')

    def test_forbidden_imports_and_calls_are_blocked(self):
        cases = [
            'import os\ndef range_list(s, e):\n    return []',
            'import socket\ndef range_list(s, e):\n    return []',
            'import subprocess\ndef range_list(s, e):\n    return []',
            'def range_list(s, e):\n    open("/etc/passwd")\n    return []',
            'def range_list(s, e):\n    return __import__("os")',
            'def range_list(s, e):\n    return ().__class__',
            'def range_list(s, e):\n    return eval("1")',
        ]
        for code in cases:
            with self.subTest(code=code):
                result = self.run_code(code)
                self.assertEqual(result.status, 'blocked', result.detail)

    def test_output_spam_is_buffered_and_does_not_break_grading(self):
        code = 'def range_list(start, stop):\n    print("x" * 100000)\n    return list(range(start, stop))\n'
        result = self.run_code(code)
        self.assertEqual(result.status, 'pass')
        self.assertLessEqual(len(result.stdout), sandbox.DEFAULT_OUTPUT)

    def test_hardcoded_visible_answer_fails_hidden_tests(self):
        visible = self.item['visible_tests'][0]['expected']
        code = f'def range_list(start, stop):\n    return {visible}\n'
        self.assertEqual(self.run_code(code).status, 'wrong_answer')

    def test_same_seed_same_item(self):
        a = ig.generate('range_stop_pos', 42, scaffold='L3')
        b = ig.generate('range_stop_pos', 42, scaffold='L3')
        self.assertEqual(a['solution'], b['solution'])
        self.assertEqual(a['fingerprint'], b['fingerprint'])

    def test_every_template_solution_passes_hidden_tests(self):
        for template_id in ig.TEMPLATES:
            for seed in (0, 1, 2):
                item = ig.generate(template_id, seed, scaffold='L3')
                if item['kind'] == 'predict_output':
                    continue
                with self.subTest(template=template_id, seed=seed):
                    self.assertEqual(sandbox.run_item(item, item['solution']).status, 'pass')

    def test_public_item_hides_answers(self):
        public = ig.public_item(self.item)
        for key in ('hidden_tests', 'solution', 'misconceptions', 'answer'):
            self.assertNotIn(key, public)
        self.assertIn('visible_tests', public)


if __name__ == '__main__':
    unittest.main()
