"""Validate the pilot's requests against bounded public OpenAPI snapshots.

This is a narrow adapter for the schema keywords present in these snapshots,
not provider lifecycle or an assertion that models can execute an advertised action.
"""
import json
import math
import re
from pathlib import Path


def snapshot(endpoint):
    data=json.loads((Path(__file__).parent/'fixtures/provider-schema-snapshot.json').read_text(encoding='utf-8'))
    return data['endpoints'].get(endpoint)


def _check(value,schema,schemas,path):
    if '$ref' in schema:
        return _check(value,schemas[schema['$ref'].rsplit('/',1)[1]],schemas,path)
    if 'anyOf' in schema:
        for choice in schema['anyOf']:
            try:_check(value,choice,schemas,path);return
            except ValueError:pass
        raise ValueError(path+': value does not match the verified API alternatives')
    kind=schema.get('type')
    ok={'object':isinstance(value,dict),'array':isinstance(value,list),
        'string':isinstance(value,str),'boolean':isinstance(value,bool),'null':value is None,
        'integer':isinstance(value,int) and not isinstance(value,bool),
        'number':isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)}
    if kind not in ok or not ok[kind]:raise ValueError(path+': wrong API input type')
    if 'enum' in schema and value not in schema['enum']:raise ValueError(path+': unsupported API enum')
    if kind in ('number','integer'):
        if value<schema.get('minimum',-math.inf) or value>schema.get('maximum',math.inf):raise ValueError(path+': outside API range')
    if kind=='object':
        if any(key not in value for key in schema.get('required',[])):raise ValueError(path+': missing API field')
        props=schema.get('properties',{})
        for key,item in value.items():
            if key not in props:raise ValueError(path+': field absent from verified schema: '+key)
            _check(item,props[key],schemas,path+'.'+key)
    if kind=='array':
        if not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',math.inf):raise ValueError(path+': invalid API list size')
        for item in value:_check(item,schema['items'],schemas,path+'[]')
    if kind=='string':
        if not schema.get('minLength',0)<=len(value)<=schema.get('maxLength',math.inf):raise ValueError(path+': invalid API string length')
        if 'pattern' in schema and re.search(schema['pattern'],value) is None:raise ValueError(path+': invalid API string')


def validate_arguments(endpoint,arguments,*,required=True):
    record=snapshot(endpoint)
    if record is None:
        if required:raise ValueError('No verified API schema for production route')
        return None  # explicitly offline unknown/mock endpoint
    _check(arguments,record['schemas'][record['input_name']],record['schemas'],'input')
    # This semantic input limit is also stated in the official FLUX API, although
    # its current JSON schema omits maxItems and silently discards extras.
    if endpoint=='fal-ai/flux-2/edit' and not 1<=len(arguments['image_urls'])<=4:
        raise ValueError('FLUX reference list must contain one through four images')
    return record['source_sha256']
