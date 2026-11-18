"""Declarative graph descriptors and pluggable import loaders."""
import copy
import importlib
import re
from jsonschema import Draft202012Validator

NAME=re.compile(r'^[a-z][a-z0-9_-]*$')


def check_descriptor(descriptor):
    d=copy.deepcopy(descriptor)
    if not NAME.fullmatch(d['name']): raise ValueError('Invalid graph name')
    if d['kind'] not in ('primary','traceability'): raise ValueError('Invalid graph kind')
    if not isinstance(d.get('loader'),str) or ':' not in d['loader']: raise ValueError('A module:function loader is required')
    for key in ('node_schema','edge_schema'): Draft202012Validator.check_schema(d[key])
    if d['kind']=='traceability':
        for key in ('source_graph','target_graph','link_schema'):
            if key not in d: raise ValueError('Trace descriptor requires '+key)
        Draft202012Validator.check_schema(d['link_schema'])
    return d


def load(descriptor, document, context):
    module,function=descriptor['loader'].split(':',1)
    if module != 'onboarding.graphlib.loaders' or function not in ('json_graph','dfd','reconciliation'):
        raise ValueError('Untrusted loader; register application code explicitly')
    return getattr(importlib.import_module(module),function)(copy.deepcopy(document),copy.deepcopy(descriptor),context)


def select_trace(store,name=None):
    if name is None:
        names=store.names('traceability')
        if len(names)!=1: raise ValueError('Select a traceability graph by name: '+', '.join(names))
        name=names[0]
    if store.descriptor(name)['kind']!='traceability': raise ValueError('Expected traceability graph')
    return name
