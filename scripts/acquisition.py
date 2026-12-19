import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BASE = 'https://example.invalid/maskinonge-test/event/'


def read_records(path):
    records = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(records, list):
        raise ValueError('Expected API array')
    return records


def identity(record):
    value = record.get('id') if isinstance(record, dict) else None
    if type(value) is int and value >= 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r'[0-9]+', value):
        return value
    return None


def classify(records):
    ids = [identity(r) for r in records]
    counts = Counter(i for i in ids if i is not None)
    return [(i, 'excluded' if i is None else 'unresolved' if counts[i] != 1 else 'candidate') for i in ids]


def prepare(source, target):
    records = read_records(source)
    rows = classify(records)
    Path(target).write_text(json.dumps([r for r, (_, status) in zip(records, rows) if status == 'candidate'], ensure_ascii=False), encoding='utf-8')


def account(source, payload, started, cycle, execution, output, outcomes):
    from rdflib import Graph, Namespace, RDF, URIRef, Literal
    schema = Namespace('http://schema.org/')
    records = read_records(source)
    rows = classify(records)
    graph = Graph().parse(payload, format='turtle')
    expected = {URIRef(BASE + i) for i, status in rows if status == 'candidate'}
    if set(graph.subjects()) - expected:
        raise ValueError('Unexpected RDF subject in candidate')
    results = []
    for index, (i, status) in enumerate(rows):
        reason = {'excluded': 'invalid_id', 'unresolved': 'duplicate_id'}.get(status)
        if status == 'candidate':
            subject = URIRef(BASE + i)
            types = set(graph.objects(subject, RDF.type))
            identifiers = set(graph.objects(subject, schema.identifier))
            if schema.Event in types and len(identifiers) == 1 and all(isinstance(v, Literal) and str(v) == i for v in identifiers):
                status, reason = 'converted', None
            else:
                status, reason = 'unresolved', 'missing_or_mismatched_event'
                graph.remove((subject, None, None))
        results.append({'index': index, 'source_id': i, 'status': status, 'reason': reason})
    if any(r['reason'] == 'missing_or_mismatched_event' for r in results):
        graph.serialize(destination=payload, format='turtle')
    counts = Counter(r['status'] for r in results)
    raw = Path(payload).read_bytes()
    finished = datetime.now(timezone.utc)
    start = datetime.fromisoformat(started.replace('Z', '+00:00'))
    if cycle <= 0 or start.tzinfo is None or start > finished or not re.fullmatch(r'[0-9]+:[0-9]+', execution):
        raise ValueError('Invalid cycle, execution or timestamps')
    manifest = {'schema_version': 1, 'refresh_cycle_id': cycle, 'provider': 'github_actions', 'execution_id': execution,
        'status': 'completed_with_issues' if counts['excluded'] or counts['unresolved'] else 'completed',
        'started_at': start.isoformat(), 'finished_at': finished.isoformat(),
        'inventory': {'received': len(records), **{k: counts[k] for k in ('converted', 'excluded', 'unresolved')},
                      'complete': False if counts['unresolved'] else None},
        'payload': {'format': 'turtle', 'file': Path(payload).name, 'sha256': hashlib.sha256(raw).hexdigest(), 'byte_size': len(raw)}}
    Path(output).write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    Path(outcomes).write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(json.dumps(manifest['inventory']))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('source'); prep.add_argument('target')
    acc = sub.add_parser('account')
    for name in ('source', 'payload', 'started'):
        acc.add_argument(name)
    acc.add_argument('cycle', type=int)
    for name in ('execution', 'output', 'outcomes'):
        acc.add_argument(name)
    a = p.parse_args()
    if a.command == 'prepare':
        prepare(a.source, a.target)
    else:
        account(a.source, a.payload, a.started, a.cycle, a.execution, a.output, a.outcomes)
