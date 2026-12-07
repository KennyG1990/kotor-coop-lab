"""Unit, negative-path, and mocked GitHub REST+GraphQL tests for `tools/sync_github_projects.py`."""
import importlib.util
import io
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_sync_mod():
    import sys
    spec = importlib.util.spec_from_file_location('sync_github_projects', ROOT / 'tools' / 'sync_github_projects.py')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


sync_mod = _load_sync_mod()


class _FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _write_spec(path: Path, *, spec_id: str = 'TEST-1', status: str = 'Todo', missing_heading: str | None = None):
    headings = [
        '## Problem',
        '## Scope & Target Functions',
        '## Design & Contracts',
        '## Acceptance Criteria',
        '## Negative & Edge-Case Checks',
        '## Validation',
    ]
    sections = []
    for h in headings:
        if h == missing_heading:
            continue
        sections.append(f'{h}\n\nDetails for {spec_id}.')
    content = '\n'.join([
        '---',
        f'id: {spec_id}',
        f'title: Sample Spec {spec_id}',
        'repo: kotor-unscripted',
        'milestone: v0.9.0-mmo-pillars',
        f'status: {status}',
        'labels: enhancement, crafting',
        'source_ref: kotor_player2/mmo_crafting.py',
        'commits: abc1234',
        'validation: pytest',
        '---',
        '',
        *sections,
        '',
    ])
    path.write_text(content, encoding='utf-8')


def test_load_specs_rejects_duplicates_and_missing_sections(tmp_path):
    d_dup = tmp_path / 'dup'
    d_dup.mkdir()
    _write_spec(d_dup / 'a.md', spec_id='DUP-1')
    _write_spec(d_dup / 'b.md', spec_id='DUP-1')
    with pytest.raises(ValueError, match='Duplicate spec ID'):
        sync_mod.load_specs(d_dup)

    d_bad = tmp_path / 'bad'
    d_bad.mkdir()
    _write_spec(d_bad / 'bad.md', spec_id='BAD-1', missing_heading='## Validation')
    with pytest.raises(ValueError, match="missing required section '## Validation'"):
        sync_mod.load_specs(d_bad)


def test_dry_run_validates_live_specs_and_prints_expected_format(tmp_path, capsys):
    _write_spec(tmp_path / 'one.md', spec_id='X-1', status='Done')
    rc = sync_mod.main(['--specs-dir', str(tmp_path), '--dry-run'])
    assert rc == 0
    out = capsys.readouterr().out
    assert '[DRY-RUN] Validated 1 atomic spec sheets' in out
    assert '[X-1] Sample Spec X-1 | state=closed | board=Done' in out


def test_sync_to_github_is_idempotent_across_rest_and_graphql(tmp_path):
    _write_spec(tmp_path / 's1.md', spec_id='C-1', status='Done')
    _write_spec(tmp_path / 's2.md', spec_id='C-2', status='In Progress')
    specs = sync_mod.load_specs(tmp_path)

    state = {'created': [], 'patched': [], 'proj_added': [], 'proj_status': []}

    def fake_opener(req, timeout=30.0):
        method = req.get_method()
        url = req.full_url
        if url.endswith('/labels?per_page=100&page=1'):
            return _FakeResponse(json.dumps([{'name': 'enhancement'}]).encode('utf-8'))
        if url.endswith('/labels') and method == 'POST':
            body = json.loads(req.data.decode('utf-8'))
            return _FakeResponse(json.dumps({'name': body['name']}).encode('utf-8'), status=201)
        if 'milestones?state=all' in url and method == 'GET':
            return _FakeResponse(json.dumps([{'number': 7, 'title': 'v0.9.0-mmo-pillars'}]).encode('utf-8'))
        if '/issues?state=all' in url and method == 'GET':
            # C-1 already exists & matches? Simulate C-1 open needing close+patch, C-2 new.
            return _FakeResponse(json.dumps([
                {
                    'number': 11,
                    'node_id': 'ISS_11',
                    'html_url': 'https://github.com/KennyG1990/kotor-unscripted/issues/11',
                    'title': specs[0].issue_title,
                    'body': 'old-body',
                    'state': 'open',
                    'milestone': {'number': 7},
                    'labels': [{'name': 'enhancement'}, {'name': 'crafting'}],
                }
            ]).encode('utf-8'))
        if url.endswith('/issues') and method == 'POST':
            body = json.loads(req.data.decode('utf-8'))
            state['created'].append(body['title'])
            return _FakeResponse(json.dumps({
                'number': 12,
                'node_id': 'ISS_12',
                'html_url': 'https://github.com/KennyG1990/kotor-unscripted/issues/12',
                'title': body['title'],
            }).encode('utf-8'), status=201)
        if '/issues/11' in url and method == 'PATCH':
            body = json.loads(req.data.decode('utf-8'))
            state['patched'].append(body['state'])
            return _FakeResponse(json.dumps({
                'number': 11,
                'node_id': 'ISS_11',
                'html_url': 'https://github.com/KennyG1990/kotor-unscripted/issues/11',
                'title': body['title'],
            }).encode('utf-8'))
        if url.endswith('/graphql'):
            gql = json.loads(req.data.decode('utf-8'))
            q = gql['query']
            if 'projectsV2(' in q:
                return _FakeResponse(json.dumps({
                    'data': {
                        'user': {
                            'id': 'U_1',
                            'projectsV2': {'nodes': [{'id': 'PVT_9', 'number': 9, 'title': 'KotOR: Unscripted'}]},
                        }
                    }
                }).encode('utf-8'))
            if 'fieldValueByName' in q:
                return _FakeResponse(json.dumps({
                    'data': {
                        'node': {
                            'fields': {
                                'nodes': [{
                                    'id': 'FLD_STATUS',
                                    'name': 'Status',
                                    'options': [
                                        {'id': 'OPT_TODO', 'name': 'Todo'},
                                        {'id': 'OPT_PROG', 'name': 'In Progress'},
                                        {'id': 'OPT_DONE', 'name': 'Done'},
                                    ],
                                }]
                            },
                            'items': {
                                'pageInfo': {'hasNextPage': False, 'endCursor': None},
                                'nodes': [{
                                    'id': 'ITEM_11',
                                    'content': {'url': 'https://github.com/KennyG1990/kotor-unscripted/issues/11', 'id': 'ISS_11'},
                                    'fieldValueByName': {'optionId': 'OPT_TODO'},
                                }],
                            },
                        }
                    }
                }).encode('utf-8'))
            if 'addProjectV2ItemById' in q:
                state['proj_added'].append(gql['variables']['contentId'])
                return _FakeResponse(json.dumps({
                    'data': {'addProjectV2ItemById': {'item': {'id': 'ITEM_12'}}}
                }).encode('utf-8'))
            if 'updateProjectV2ItemFieldValue' in q:
                state['proj_status'].append((gql['variables']['itemId'], gql['variables']['optionId']))
                return _FakeResponse(json.dumps({
                    'data': {'updateProjectV2ItemFieldValue': {'projectV2Item': {'id': gql['variables']['itemId']}}}
                }).encode('utf-8'))
        raise AssertionError(f'Unexpected request: {method} {url}')

    res = sync_mod.sync_to_github(
        specs,
        owner='KennyG1990',
        repo='KennyG1990/kotor-unscripted',
        project_title='KotOR: Unscripted',
        token='tok_test',
        opener=fake_opener,
    )
    assert res['created_labels'] == 1
    assert res['created_issues'] == 1
    assert res['updated_issues'] == 1
    assert res['project_added'] == 1
    assert res['project_status_updated'] == 2
    assert state['created'] == ['[C-2] Sample Spec C-2']
    assert state['patched'] == ['closed']
    assert state['proj_added'] == ['ISS_12']
    assert ('ITEM_11', 'OPT_DONE') in state['proj_status']
    assert ('ITEM_12', 'OPT_PROG') in state['proj_status']
