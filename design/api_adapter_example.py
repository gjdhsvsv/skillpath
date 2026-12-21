"""Inspect planning candidates. The default mode estimates cost offline."""

import argparse
import json
import os
from decimal import Decimal
from math import isfinite
from pathlib import Path
from urllib.request import Request, urlopen

from reference_rules import model_cost, validate_candidate


HERE = Path(__file__).resolve().parent
INPUT_LIMIT = 12_000
OUTPUT_LIMIT = 8_000
REQUEST_TIMEOUT_SECONDS = 20


def load_schema_validator():
    # Import lazily so the demo and default dry run use only the standard library.
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry
    except ImportError as error:
        raise SystemExit('Schema validation requires jsonschema. Install with python -m pip install "jsonschema>=4.18,<5".') from error
    schema = json.loads((HERE / 'plan_candidate.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(schema)
    # An empty registry resolves local references and forbids network retrieval.
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER, registry=Registry())


def reject_non_json(value):
    raise ValueError(f'Non-JSON constant: {value}')


def finite_float(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError('JSON number outside supported range.')
    return number


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON object key.')
        result[key] = value
    return result


def read_json(text):
    return json.loads(text, parse_constant=reject_non_json, parse_float=finite_float, object_pairs_hook=unique_keys)


def outcome(*, reason=None, issues=(), candidate=None, usage=None):
    return {
        'validation_status': 'accepted' if reason is None else 'rejected',
        'reason': reason,
        'validation_issues': list(issues),
        'candidate': candidate,
        'usage': usage,
        'publish_permitted_by_this_script': False,
    }


def inspect_response(response, context, validator):
    """Check provider metadata, candidate structure, then business constraints."""
    choices = response.get('choices') if isinstance(response, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return outcome(reason='invalid_envelope', issues=['Expected one completion choice.'])
    choice = choices[0]
    usage = response.get('usage')
    finish_reason = choice.get('finish_reason')
    if finish_reason == 'length':
        return outcome(reason='truncated_output', issues=['Provider reported a length limit.'], usage=usage)
    if finish_reason == 'content_filter':
        return outcome(reason='refused_output', issues=['Provider reported filtered output.'], usage=usage)
    if finish_reason != 'stop':
        return outcome(reason='incomplete_output', issues=['Provider did not report normal completion.'], usage=usage)
    message = choice.get('message')
    if not isinstance(message, dict):
        return outcome(reason='invalid_envelope', issues=['Missing completion message.'], usage=usage)
    if message.get('refusal'):
        return outcome(reason='refused_output', issues=['Provider reported a refusal.'], usage=usage)
    content = message.get('content')
    if content is None or (isinstance(content, str) and not content.strip()):
        return outcome(reason='empty_output', issues=['Provider returned no candidate text.'], usage=usage)
    if not isinstance(content, str):
        return outcome(reason='invalid_envelope', issues=['Candidate text must be a string.'], usage=usage)
    try:
        candidate = read_json(content)
    except (ValueError, RecursionError):
        return outcome(reason='invalid_json', issues=['Candidate text must be an unambiguous JSON value.'], usage=usage)
    if not isinstance(candidate, dict):
        return outcome(reason='non_object', issues=['Candidate must be a JSON object.'], usage=usage)
    schema_issues = sorted({
        f'{error.json_path}: {error.validator}' for error in validator.iter_errors(candidate)
    })
    if schema_issues:
        return outcome(reason='schema_violation', issues=schema_issues, usage=usage)
    issues = validate_candidate(candidate, context)
    if issues:
        return outcome(reason='business_rule_violation', issues=issues, usage=usage)
    return outcome(candidate=candidate, usage=usage)


def request_payload(context):
    prompts = json.loads((HERE / 'runtime_prompts.json').read_text(encoding='utf-8'))
    user = json.dumps(context, ensure_ascii=False, separators=(',', ':'))
    system = prompts['runtime_scheduler']
    # UTF-8 byte estimate plus framing reserve. Use the provider tokenizer for a live budget.
    token_bound = len((system + user).encode('utf-8')) + 512
    if token_bound > INPUT_LIMIT:
        raise SystemExit('Context is too large. Summarize or split before calling.')
    payload = {
        'model': 'deepseek-flash',
        'thinking': {'type': 'disabled'},
        'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
        'response_format': {'type': 'json_object'},
        'max_tokens': OUTPUT_LIMIT,
    }
    return payload, token_bound


def emit(result, mode, network_called):
    print(json.dumps({'mode': mode, 'network_called': network_called, **result}, ensure_ascii=False, indent=2))
    return int(result['validation_status'] == 'rejected')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('context', type=Path, help='Trusted planning context JSON.')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--execute', action='store_true', help='Request a candidate from DeepSeek.')
    modes.add_argument('--validate-response', type=Path, help='Validate a saved chat completion response offline.')
    args = parser.parse_args(argv)
    context = read_json(args.context.read_text(encoding='utf-8-sig'))

    if args.validate_response:
        validator = load_schema_validator()
        try:
            response = read_json(args.validate_response.read_text(encoding='utf-8-sig'))
        except (ValueError, RecursionError):
            result = outcome(reason='invalid_envelope', issues=['Response file must be unambiguous JSON.'])
        else:
            result = inspect_response(response, context, validator)
        return emit(result, 'validate-response', False)

    payload, token_bound = request_payload(context)
    reserved = model_cost(INPUT_LIMIT, OUTPUT_LIMIT)
    if not args.execute:
        print(json.dumps({
            'mode': 'dry-run', 'model': payload['model'], 'input_upper_bound': token_bound,
            'output_cap': OUTPUT_LIMIT, 'maximum_text_cost_rmb': str(reserved),
            'cost_basis': '2026-10-23_srs_rate_example',
            'network_called': False, 'publish_permitted_by_this_script': False,
        }, ensure_ascii=False))
        return 0

    key = os.environ.get('DEEPSEEK_API_KEY')
    if not key:
        raise SystemExit('DEEPSEEK_API_KEY is required for --execute.')
    if reserved > Decimal('0.10'):
        raise SystemExit('Budget estimate exceeds the example limit.')
    validator = load_schema_validator()
    request = Request(
        'https://api.deepseek.com/chat/completions',
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key},
        method='POST',
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            provider_response = read_json(response.read().decode('utf-8'))
    except OSError:
        result = outcome(reason='transport_error', issues=['Provider request failed or timed out.'])
    except (ValueError, RecursionError):
        result = outcome(reason='invalid_envelope', issues=['Provider response must be unambiguous JSON.'])
    else:
        result = inspect_response(provider_response, context, validator)
    return emit(result, 'execute', True)


if __name__ == '__main__':
    raise SystemExit(main())
