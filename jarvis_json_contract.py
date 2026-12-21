"""Constrain explicit, self-contained JSON answers to a supported schema subset."""
import json
import math
import re
from decimal import Decimal, InvalidOperation


def read_json(text, precise=False):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = value
        return result
    def invalid(_):
        raise ValueError('Non-finite JSON number')
    def finite_float(raw):
        if precise:
            try:value=Decimal(raw)
            except InvalidOperation as exc:raise ValueError('Invalid JSON number') from exc
            if not value.is_finite() or abs(value.adjusted())>1000 or len(value.as_tuple().digits)>1000:
                raise ValueError('JSON number exceeds supported precision')
            return value
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError('Non-finite JSON number')
        return value
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid, parse_float=finite_float)


def number(value):
    if type(value) is Decimal:return value.is_finite()
    return type(value) in (int, float) and (type(value) is int or math.isfinite(value))


def supported(schema, depth=0):
    if depth > 8 or not isinstance(schema, dict):
        return False
    kind = schema.get('type')
    if kind not in ('object','array','string','integer','number','boolean','null'):
        return False
    allowed = {'type','title','description','enum','const'}
    allowed.update({
        'object':{'properties','required','additionalProperties'},
        'array':{'items','minItems','maxItems'},
        'string':{'minLength','maxLength'},
        'integer':{'minimum','maximum'}, 'number':{'minimum','maximum'},
        'boolean':set(), 'null':set(),
    }[kind])
    if set(schema)-allowed:
        return False
    if any(not isinstance(schema[k], str) or len(schema[k]) > 1000
           for k in ('title','description') if k in schema):
        return False
    if 'enum' in schema and (not isinstance(schema['enum'], list) or not 1 <= len(schema['enum']) <= 32
            or any(isinstance(x, (dict,list)) for x in schema['enum'])):
        return False
    if 'const' in schema and isinstance(schema['const'], (dict,list)):
        return False
    if kind == 'object':
        props = schema.get('properties', {})
        required = schema.get('required', [])
        if (not isinstance(props, dict) or len(props)>32 or
                any(not isinstance(k,str) or len(k)>120 or not supported(v,depth+1) for k,v in props.items()) or
                not isinstance(required,list) or any(not isinstance(k,str) or k not in props for k in required) or
                len(set(required))!=len(required) or type(schema.get('additionalProperties',True)) is not bool):
            return False
    if kind == 'array' and not supported(schema.get('items'), depth+1):
        return False
    for lo, hi in (('minItems','maxItems'),('minLength','maxLength')):
        if any(type(schema[k]) is not int or not 0<=schema[k]<=4096 for k in (lo,hi) if k in schema):
            return False
        if lo in schema and hi in schema and schema[lo]>schema[hi]:
            return False
    if any(not number(schema[k]) for k in ('minimum','maximum') if k in schema):
        return False
    return not ('minimum' in schema and 'maximum' in schema and schema['minimum']>schema['maximum'])


def same(a, b):
    # JSON booleans and numbers have distinct types.
    if number(a) and number(b):return Decimal(str(a))==Decimal(str(b))
    return (type(a) is bool)==(type(b) is bool) and a==b


def valid(value, schema):
    kind = schema['type']
    integer=(value==value.to_integral_value() if type(value) is Decimal else
             number(value) and value%1==0)
    matches = {
        'object':isinstance(value,dict), 'array':isinstance(value,list),
        'string':isinstance(value,str), 'integer':integer,
        'number':number(value), 'boolean':type(value) is bool, 'null':value is None,
    }
    if not matches[kind] or ('const' in schema and not same(value,schema['const'])):
        return False
    if 'enum' in schema and not any(same(value,v) for v in schema['enum']):
        return False
    if kind == 'object':
        props = schema.get('properties',{})
        if any(k not in value for k in schema.get('required',[])):
            return False
        return all(valid(v,props[k]) if k in props else schema.get('additionalProperties',True)
                   for k,v in value.items())
    if kind == 'array':
        return (schema.get('minItems',0)<=len(value)<=schema.get('maxItems',len(value))
                and all(valid(v,schema['items']) for v in value))
    if kind == 'string':
        return schema.get('minLength',0)<=len(value)<=schema.get('maxLength',len(value))
    if kind in ('number','integer'):
        value=Decimal(str(value))
        return (Decimal(str(schema.get('minimum',value)))<=value<=
                Decimal(str(schema.get('maximum',value))))
    return True


def extract(task):
    if not isinstance(task,str) or len(task)>20000:
        return None
    marker = re.search(r'\bJSON Schema:\s*',task,re.I)
    if not marker:
        return None
    request, raw = task[:marker.start()], task[marker.end():].strip()
    if not re.search(r'\b(?:return|respond|output|answer|produce)\s+(?:only\s+)?(?:a\s+)?JSON\b',request,re.I):
        return None
    if re.search(r'\b(?:files?|workspace|repository|search|browse|latest|current|today|'
                 r'read|fetch|inspect|inbox|email|mail|calendar|online|network|tools?|'
                 r'execute|run|send|publish|deploy|write|modify|update|build|create|install)\b|https?://',request,re.I):
        return None
    fence = re.fullmatch(r'\x60{3}(?:json)?\s*\n(.*?)\n?\x60{3}',raw,re.S|re.I)
    if fence:
        raw = fence[1].strip()
    if len(raw)>12000:
        return None
    try:
        schema = read_json(raw)
        if read_json(json.dumps(schema),precise=True)!=read_json(raw,precise=True):
            return None
        return schema if supported(schema) and schema['type'] in ('object','array') else None
    except (ValueError, TypeError, RecursionError):
        return None


def calculate_ledger(task, schema):
    """Handle an explicitly specified sequence of signed integer-cent transactions."""
    if (schema.get('type') != 'object' or set(schema.get('properties', {})) != {'balances','final','debits'}
            or set(schema.get('required', [])) != {'balances','final','debits'}):
        return None
    props=schema['properties']
    if (props['balances'].get('type')!='array' or props['balances'].get('items',{}).get('type')!='integer'
            or props['final'].get('type')!='integer' or props['debits'].get('type')!='integer'):
        return None
    request=re.split(r'\bJSON Schema:\s*',task,maxsplit=1,flags=re.I)[0].strip()
    match=re.fullmatch(
        r'Return only JSON\.\s*Starting balance(?: of)?\s+(\d{1,12}) cents\.\s*'
        r'Apply\s+([+-]\d{1,12}(?:\s*,\s*[+-]\d{1,12}){0,99}) cents in order\.\s*'
        r'Report balances after each transaction, final balance, and total debits\.',request,re.I)
    if not match:return None
    balance=int(match[1]);transactions=[int(v.strip()) for v in match[2].split(',')]
    balances=[]
    for transaction in transactions:
        balance+=transaction;balances.append(balance)
    value={'balances':balances,'final':balance,'debits':sum(-v for v in transactions if v<0)}
    if not valid(value,schema):return None
    return {'status':'verified','answer':json.dumps(value,separators=(',',':')),'schema_checked':True}


def answer(api, task):
    schema = extract(task)
    if schema is None:
        return None
    calculated=calculate_ledger(task,schema)
    if calculated is not None:return calculated
    messages = [
        {'role':'system','content':'Return only JSON matching the supplied schema. '
         'Follow all instructions and use only the information provided.'},
        {'role':'user','content':task},
    ]
    for _ in range(2):
        try:
            response = api.request('/v1/chat/completions', {
                'model':'local-agent','messages':messages,'temperature':0,'seed':42,
                'max_tokens':2048,'stream':False,'cache_prompt':True,
                'chat_template_kwargs':{'enable_thinking':False},
                'response_format':{'type':'json_schema','json_schema':{'name':'answer','schema':schema}},
            })
        except OSError:
            # Let the normal agent path handle server errors and recovery.
            return None
        choice = response['choices'][0]
        text = choice.get('message',{}).get('content') or ''
        try:
            if choice.get('finish_reason')!='stop' or len(text)>16000:
                raise ValueError('Incomplete JSON')
            value = read_json(text,precise=True)
            if not valid(value,schema):
                raise ValueError('Schema mismatch')
            return {'status':'completed_unverified','answer':text.strip(),
                    'schema_checked':True}
        except (ValueError, TypeError, RecursionError):
            messages.append({'role':'user','content':'The previous response did not match the schema. '
                             'Return a complete JSON value matching it.'})
    return {'status':'incomplete','answer':'A complete JSON response matching the schema could not be produced.'}
