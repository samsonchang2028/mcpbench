"""Pure metadata for hosted execution; historical oracle tasks remain immutable."""
from copy import deepcopy
import json
from . import validate as c
from referencing import Resource

SCHEMA = json.loads((c.ROOT/'hosted-runtime/v1/schema.json').read_text())
# hosted-runtime/v2 adds only the strategy-attributed runtime manifest of pinned runs.
SCHEMA_V2 = json.loads((c.ROOT/'hosted-runtime/v2/schema.json').read_text())
V2_ENTRYPOINTS = frozenset(SCHEMA_V2['$defs'])


def _registry():
    from .hosted_validate import REGISTRY as HOSTED
    return (HOSTED.with_resource(SCHEMA['$id'], Resource.from_contents(SCHEMA))
            .with_resource(SCHEMA_V2['$id'], Resource.from_contents(SCHEMA_V2)))


REGISTRY = _registry()
ENTRYPOINTS = frozenset(SCHEMA['$defs'])


def validate(name, value):
    c._require(name in ENTRYPOINTS or name in V2_ENTRYPOINTS, 'unknown hosted runtime contract')
    c._walk(value)
    schema_id = SCHEMA_V2['$id'] if name in V2_ENTRYPOINTS else SCHEMA['$id']
    errors = c.StrictValidator({'$ref':schema_id+'#/$defs/'+name},registry=REGISTRY,format_checker=c.FORMATS).iter_errors(value)
    c._require(next(errors,None) is None, 'hosted runtime shape')
    if name == 'HostedEvaluatorConfig':
        validate('HostedRuntimeTask',value['runtime_task'])
        c.validate('HostedConfig',value['hosted_config'])
        pinned = value['invocation'].get('schema_version') == 2
        c.validate('HostedInvocationV2' if pinned else 'HostedInvocation',value['invocation'])
        c.validate('RunMapping',value['mapping'])
        c._require(value['hosted_config_hash']==c.canonical_hash(value['hosted_config']) and value['hosted_config']==value['invocation']['config'], 'hosted runtime config binding')
        request = value['invocation']['request']
        c._require(value['runtime_task']['budgets']==request['budgets'] and value['runtime_task']['task_id']==request['task_id'], 'hosted runtime task binding')
        c._require(all(value['mapping'][k]==request[k] for k in ('run_id','attempt_id','principal_id')), 'hosted runtime mapping binding')
    if name in ('HostedRuntimeManifest','HostedRuntimeManifestV2'):
        c._require(value['hosted_config_hash'] != value['evaluator_config_hash'], 'hosted config domains confused')
    if name == 'HostedRuntimeManifestV2':
        pin = value['retrieval']
        c._require(value['strategy'] == pin['exposure'] and (value['index_file'] is None) == (pin['index_sha256'] is None), 'hosted runtime strategy binding')


def runtime_task(task, config):
    c.validate('Task',task); c.validate('HostedConfig',config)
    budgets = deepcopy(task['budgets'])
    for public, configured in [('context_tokens','context_tokens'),('output_tokens','completion_tokens'),('model_turns','model_requests'),('tool_calls','tool_calls'),('transient_retries','transient_retries'),('model_timeout_ms','model_timeout_ms'),('task_timeout_ms','task_timeout_ms')]:
        budgets[public] = config[configured]
    value = dict(schema_version=1,kind='mcpbench.hosted-runtime-task',task_id=task['task_id'],source_task_hash=c.canonical_hash(task),budgets=budgets)
    validate('HostedRuntimeTask',value)
    return value
