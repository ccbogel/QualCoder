# -*- coding: utf-8 -*-

"""
Strict API schemas and local validation for MCP controller responses.

---

This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

from copy import deepcopy
import json
from typing import Any

from jsonschema import Draft202012Validator


MCP_CONTROL_SCHEMA_NAMES = frozenset({
    'mcp_planner_control', 'mcp_replanner_control', 'mcp_reflection_control',
})
_READ_WINDOW_FIELDS = ('start', 'length', 'line_start', 'line_end')
MCP_CONTROL_FORMAT_INSTRUCTIONS = (
    'For MCP calls in this response, encode tools/call params.arguments as a JSON '
    'string containing an object, for example "{\\"name\\": \\"value\\"}". '
    'For resources/list, resources/templates/list, and tools/list, params contains only cursor. '
    'Set cursor to null for the first page. '
    'For resources/read, params contains uri, start, length, line_start, and line_end. '
    'Use either start/length or line_start/line_end and set the unused window fields to null. '
    'Keep params itself an object. Include every controller field shown in the phase instructions. '
    'Use an empty string ("") for unused text fields. '
    'Use proposed_next_calls only for ask_user. For other actions, set it to []. '
    'For call_mcp and final_answer, set user_decision_required to false and use empty strings '
    'for decision_question and decision_context.'
)


def mcp_call_json_schema() -> dict[str, Any]:
    """Return closed MCP call variants supported by strict Structured Outputs."""
    empty_params = {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False}
    list_params = {
        'type': 'object',
        'properties': {'cursor': {'type': ['string', 'null']}},
        'required': ['cursor'],
        'additionalProperties': False,
    }
    read_params = {
        'type': 'object',
        'properties': {
            'uri': {'type': 'string'},
            'start': {'type': ['number', 'string', 'null']},
            'length': {'type': ['number', 'string', 'null']},
            'line_start': {'type': ['integer', 'null']},
            'line_end': {'type': ['integer', 'null']},
        },
        'required': ['uri', *_READ_WINDOW_FIELDS],
        'additionalProperties': False,
    }
    tool_params = {
        'type': 'object',
        'properties': {
            'name': {'type': 'string'},
            'arguments': {
                'type': 'string',
                'description': 'A JSON-encoded object with the arguments from the discovered tool schema.',
            },
        },
        'required': ['name', 'arguments'],
        'additionalProperties': False,
    }
    variants = []
    for method_name, params_schema in (
        ('initialize', empty_params),
        ('resources/list', list_params),
        ('resources/templates/list', list_params),
        ('resources/read', read_params),
        ('tools/list', list_params),
        ('tools/call', tool_params),
    ):
        variants.append({
            'type': 'object',
            'properties': {
                'method': {'type': 'string', 'enum': [method_name]},
                'params': params_schema,
            },
            'required': ['method', 'params'],
            'additionalProperties': False,
        })
    return {'anyOf': variants}


def mcp_control_json_schema(reflection: bool = False) -> dict[str, Any]:
    """Return the API schema; action-dependent rules are validated locally.

    Args:
        reflection: Whether to build a reflection rather than a planning response.
    """
    properties = {
        'action': {'type': 'string', 'enum': ['call_mcp', 'final_answer', 'ask_user']},
    }
    if reflection:
        properties['reflection_summary'] = {'type': 'string'}
    else:
        properties['plan_summary'] = {'type': 'string'}
    properties.update({
        'methodology_decision': {
            'type': 'string',
            'enum': ['allow', 'allow_with_caveat', 'reframe_and_ask', 'refuse'],
        },
        'methodology_note': {'type': 'string'},
    })
    if reflection:
        properties['continue_deferred_calls'] = {'type': 'boolean'}
    properties.update({
        'user_decision_required': {'type': 'boolean'},
        'decision_question': {'type': 'string'},
        'decision_context': {'type': 'string'},
        'proposed_next_calls': {'type': 'array', 'items': mcp_call_json_schema()},
        'revised_calls' if reflection else 'calls': {'type': 'array', 'items': mcp_call_json_schema()},
        'answer_brief': {'type': 'string'},
    })
    return {
        'type': 'object',
        'properties': properties,
        'required': list(properties),
        'additionalProperties': False,
    }


def parse_mcp_control_response(payload: Any, reflection: bool = False, *,
                               has_deferred_calls: bool = False) -> dict[str, Any]:
    """Validate one controller response and decode calls before they can execute.

    Args:
        payload: Parsed model output, including responses without API format enforcement.
        reflection: Whether the payload belongs to the reflection phase.
        has_deferred_calls: Whether the reflection can continue an existing execution queue.

    Raises:
        ValueError: If the structure, tool arguments, or controller decisions are invalid.
    """
    if not isinstance(payload, dict):
        raise ValueError('The MCP controller response must be an object.')
    data = deepcopy(payload)
    if data.get('action') in ('call_mcp', 'final_answer') and data.get('user_decision_required') is False:
        for field_name in ('decision_question', 'decision_context'):
            if data.get(field_name) is None:
                data[field_name] = ''

    calls_key = 'revised_calls' if reflection else 'calls'
    # Accept native argument objects and normalize transport placeholders before schema validation.
    for field_name in (calls_key, 'proposed_next_calls'):
        raw_calls = data.get(field_name)
        if not isinstance(raw_calls, list):
            continue
        for call in raw_calls:
            if not isinstance(call, dict) or not isinstance(call.get('params'), dict):
                continue
            method_name = call.get('method')
            params = call['params']
            if method_name in ('resources/list', 'resources/templates/list', 'tools/list'):
                for window_field in _READ_WINDOW_FIELDS:
                    if params.get(window_field) in (None, ''):
                        params.pop(window_field, None)
                params.setdefault('cursor', None)
            elif method_name == 'resources/read':
                if params.get('cursor') in (None, ''):
                    params.pop('cursor', None)
                for optional_name in _READ_WINDOW_FIELDS:
                    params.setdefault(optional_name, None)
            elif method_name == 'tools/call' and isinstance(params.get('arguments'), dict):
                params['arguments'] = json.dumps(params['arguments'], ensure_ascii=False, allow_nan=False)

    error = next(Draft202012Validator(mcp_control_json_schema(reflection)).iter_errors(data), None)
    if error is not None:
        location = '.'.join(str(part) for part in error.absolute_path) or 'response'
        raise ValueError(f'Invalid MCP controller field {location}: {error.message}')

    for field_name in (calls_key, 'proposed_next_calls'):
        for call in data[field_name]:
            method_name = call['method']
            params = call['params']
            if method_name == 'tools/call':
                try:
                    arguments = json.loads(params['arguments'])
                    json.dumps(arguments, allow_nan=False)
                except (ValueError, TypeError) as err:
                    raise ValueError('Tool arguments must contain a JSON-encoded object.') from err
                if not isinstance(arguments, dict):
                    raise ValueError('Tool arguments must decode to an object.')
                params['arguments'] = arguments
                if not params['name'].strip():
                    raise ValueError('tools/call requires a nonempty tool name.')
            elif method_name == 'resources/read':
                if not params['uri'].strip():
                    raise ValueError('resources/read requires a nonempty URI.')
                has_character_window = params['start'] is not None or params['length'] is not None
                has_line_window = params['line_start'] is not None or params['line_end'] is not None
                if has_character_window and has_line_window:
                    raise ValueError('resources/read accepts either start/length or line_start/line_end in params.')
            # Remove only optional transport fields, preserving nulls inside tool arguments.
            for optional_name in ('cursor', *_READ_WINDOW_FIELDS):
                if optional_name in params and params[optional_name] is None:
                    del params[optional_name]

    action = data['action']
    calls = data[calls_key]
    continue_deferred = data.get('continue_deferred_calls', False)
    if data['methodology_decision'] in ('reframe_and_ask', 'refuse') and action != 'final_answer':
        raise ValueError('A blocking methodology decision requires action=final_answer.')
    if action == 'call_mcp':
        if data['proposed_next_calls']:
            raise ValueError('Only action=ask_user may include proposed_next_calls. '
                             'Put calls to execute now in the executable call list.')
        if continue_deferred and not has_deferred_calls:
            if not calls:
                raise ValueError('There are no deferred calls to continue. Set continue_deferred_calls=false '
                                 'and provide executable revised_calls, or use ask_user or final_answer.')
            data['continue_deferred_calls'] = False
        if not calls and not continue_deferred:
            raise ValueError('action=call_mcp requires executable calls or continued deferred calls.')
    elif action == 'ask_user':
        if not data['user_decision_required'] or not data['decision_question'].strip():
            raise ValueError('action=ask_user requires a user decision and a nonempty question.')
        if calls or continue_deferred:
            raise ValueError('action=ask_user must not execute or continue calls.')
    elif calls or continue_deferred or data['proposed_next_calls']:
        raise ValueError('action=final_answer must not execute, continue, or propose calls.')
    if action != 'ask_user' and (
        data['user_decision_required'] or data['decision_question'] or data['decision_context']
    ):
        raise ValueError('Only action=ask_user may request a user decision or include question/context fields.')
    return data
