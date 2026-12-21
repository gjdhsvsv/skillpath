"""Validate saved provider responses without credentials or HTTP requests."""

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


DESIGN = Path(__file__).resolve().parents[1] / 'design'
sys.path.insert(0, str(DESIGN))

import api_adapter_example as adapter


CONTEXT_FILE = DESIGN / 'context_example.json'
CONTEXT = json.loads(CONTEXT_FILE.read_text(encoding='utf-8'))
CANDIDATE = json.loads((DESIGN / 'plan_candidate_example.json').read_text(encoding='utf-8'))


def provider_response(content, finish_reason='stop'):
    return {'choices': [{'message': {'content': content}, 'finish_reason': finish_reason}]}


class CandidateAdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validator = adapter.load_schema_validator()

    def inspect(self, response):
        result = adapter.inspect_response(response, CONTEXT, self.validator)
        self.assertIs(result['publish_permitted_by_this_script'], False)
        return result

    def test_valid_response_remains_candidate_only(self):
        response = provider_response(json.dumps(CANDIDATE))
        response['usage'] = {'prompt_tokens': 100, 'completion_tokens': 20}
        result = self.inspect(response)
        self.assertEqual(result['validation_status'], 'accepted')
        self.assertEqual(result['candidate'], CANDIDATE)
        self.assertEqual(result['usage'], response['usage'])
        self.assertEqual(result['validation_issues'], [])

    def test_response_error_categories(self):
        refused = provider_response(json.dumps(CANDIDATE))
        refused['choices'][0]['message']['refusal'] = 'Unable to fulfill the request.'
        cases = [
            ({'choices': []}, 'invalid_envelope'),
            (provider_response('{"tasks":', 'length'), 'truncated_output'),
            (provider_response(None, 'content_filter'), 'refused_output'),
            (refused, 'refused_output'),
            (provider_response(None, 'tool_calls'), 'incomplete_output'),
            (provider_response('   '), 'empty_output'),
            (provider_response('{"tasks":'), 'invalid_json'),
            (provider_response('{"tasks": [], "tasks": []}'), 'invalid_json'),
            (provider_response('NaN'), 'invalid_json'),
            (provider_response('1e400'), 'invalid_json'),
            (provider_response('[]'), 'non_object'),
        ]
        for response, rejection in cases:
            with self.subTest(rejection=rejection, response=response):
                result = self.inspect(response)
                self.assertEqual(result['reason'], rejection)
                self.assertEqual(result['validation_status'], 'rejected')
                self.assertIsNone(result['candidate'])

    def test_bad_shape_never_reaches_business_rules(self):
        candidate = copy.deepcopy(CANDIDATE)
        candidate['tasks'][0]['date'] = '2026-02-30'
        candidate['tasks'][1] = 1
        with patch.object(adapter, 'validate_candidate') as business:
            result = self.inspect(provider_response(json.dumps(candidate)))
        self.assertEqual(result['reason'], 'schema_violation')
        self.assertIn('$.tasks[0].date: format', result['validation_issues'])
        self.assertIn('$.tasks[1]: type', result['validation_issues'])
        business.assert_not_called()

    def test_shape_valid_candidate_can_violate_business_rules(self):
        candidate = copy.deepcopy(CANDIDATE)
        candidate['base_plan_version'] -= 1
        candidate['tasks'][-1]['end'] = '19:49'
        result = self.inspect(provider_response(json.dumps(candidate)))
        self.assertEqual(result['reason'], 'business_rule_violation')
        self.assertIn('stale plan version', result['validation_issues'])
        self.assertTrue(any(issue.startswith('capacity exceeded') for issue in result['validation_issues']))

    def test_default_dry_run_does_not_load_validation_dependency(self):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(adapter, 'urlopen') as network, patch.object(adapter, 'load_schema_validator') as schema:
            self.assertEqual(adapter.main([str(CONTEXT_FILE)]), 0)
        self.assertEqual(json.loads(output.getvalue())['mode'], 'dry-run')
        self.assertEqual(json.loads(output.getvalue())['cost_basis'], '2026-10-23_srs_rate_example')
        network.assert_not_called()
        schema.assert_not_called()

    def test_offline_cli_checks_saved_envelope(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(adapter, 'urlopen') as network:
            response = Path(directory) / 'response.json'
            response.write_text(json.dumps(provider_response(json.dumps(CANDIDATE))), encoding='utf-8')
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(adapter.main([str(CONTEXT_FILE), '--validate-response', str(response)]), 0)
            result = json.loads(output.getvalue())
            self.assertIs(result['network_called'], False)
            self.assertIs(result['publish_permitted_by_this_script'], False)
            self.assertEqual(result['validation_status'], 'accepted')

            response.write_text('{', encoding='utf-8')
            with redirect_stdout(io.StringIO()) as rejected:
                self.assertEqual(adapter.main([str(CONTEXT_FILE), '--validate-response', str(response)]), 1)
            self.assertEqual(json.loads(rejected.getvalue())['reason'], 'invalid_envelope')
        network.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
