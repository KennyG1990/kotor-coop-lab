"""Pure-Python idempotent sync of atomic spec sheets (`docs/specs/*.md`) to GitHub Issues & Projects v2.

Replaces Windows `gh.exe` CLI calls (which fail x509 certificate verification under custom TLS roots)
with Python `urllib.request` REST + GraphQL API calls using `GITHUB_TOKEN`, `GH_TOKEN`, or `git credential fill`.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
from urllib.parse import quote
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OWNER = 'KennyG1990'
DEFAULT_REPO = 'KennyG1990/kotor-unscripted'
DEFAULT_PROJECT_TITLE = 'KotOR: Unscripted'
USER_AGENT = 'kotor-unscripted-spec-sync/1.0'

REQUIRED_META_KEYS = ('id', 'title', 'repo', 'milestone', 'status', 'labels')
ALLOWED_STATUSES = ('Todo', 'In Progress', 'Done', 'Deferred')
REQUIRED_HEADINGS = (
    '## Problem',
    '## Scope & Target Functions',
    '## Design & Contracts',
    '## Acceptance Criteria',
    '## Negative & Edge-Case Checks',
    '## Validation',
)
_LABEL_COLORS = (
    '1d76db', '0e8a16', '5319e7', 'fbca04', 'd93f0b',
    '006b75', 'c2e0c6', 'bfdadc', 'e99695', 'f9d0c4',
)


@dataclass
class SpecSheet:
    spec_id: str
    title: str
    issue_title: str
    file_name: str
    target_repo: str
    milestone: str
    status: str
    target_state: str
    project_status: str
    labels: list[str]
    body: str


def project_status_name(spec_status: str) -> str:
    if spec_status == 'Done':
        return 'Done'
    if spec_status == 'In Progress':
        return 'In Progress'
    return 'Todo'


def parse_spec_sheet(file_path: Path) -> SpecSheet:
    raw = Path(file_path).read_text(encoding='utf-8')
    normalized = raw.replace('\r\n', '\n')
    name = Path(file_path).name
    if not normalized.startswith('---\n'):
        raise ValueError(f"Spec sheet '{name}' is missing opening YAML frontmatter '---'.")
    end_idx = normalized.find('\n---\n', 4)
    if end_idx < 0:
        raise ValueError(f"Spec sheet '{name}' is missing closing YAML frontmatter '---'.")

    yaml_block = normalized[4:end_idx]
    markdown_body = normalized[end_idx + 5 :].strip()

    meta: dict[str, str] = {}
    for line in yaml_block.splitlines():
        trimmed = line.strip()
        if not trimmed:
            continue
        if ':' not in trimmed:
            raise ValueError(f"Spec sheet '{name}' has invalid frontmatter line: '{trimmed}'.")
        k, v = trimmed.split(':', 1)
        meta[k.strip()] = v.strip()

    for req_key in REQUIRED_META_KEYS:
        if not meta.get(req_key):
            raise ValueError(f"Spec sheet '{name}' is missing required frontmatter key '{req_key}'.")

    status_val = meta['status']
    if status_val not in ALLOWED_STATUSES:
        raise ValueError(
            f"Spec sheet '{name}' has invalid status '{status_val}'. Allowed: {', '.join(ALLOWED_STATUSES)}."
        )

    for heading in REQUIRED_HEADINGS:
        if not re.search(rf'(?m)^{re.escape(heading)}\s*$', markdown_body):
            raise ValueError(f"Spec sheet '{name}' is missing required section '{heading}'.")

    labels = [lbl.strip() for lbl in meta['labels'].split(',') if lbl.strip()]
    if not labels:
        raise ValueError(f"Spec sheet '{name}' must specify at least one label.")

    target_state = 'closed' if status_val == 'Done' else 'open'
    source_ref = meta.get('source_ref') or '-'
    commits_ref = meta.get('commits') or '-'
    validation_ref = meta.get('validation') or '-'
    issue_title = f"[{meta['id']}] {meta['title']}"
    header_lines = [
        '| Field | Value |',
        '|---|---|',
        f'| Spec File | `docs/specs/{name}` |',
        f"| Repo | `{meta['repo']}` |",
        f"| Milestone | `{meta['milestone']}` |",
        f'| Spec Status | `{status_val}` |',
        f'| Source Ref | {source_ref} |',
        f'| Commits | `{commits_ref}` |',
        f'| Validation | `{validation_ref}` |',
        '',
        markdown_body,
    ]
    return SpecSheet(
        spec_id=meta['id'],
        title=meta['title'],
        issue_title=issue_title,
        file_name=name,
        target_repo=meta['repo'],
        milestone=meta['milestone'],
        status=status_val,
        target_state=target_state,
        project_status=project_status_name(status_val),
        labels=labels,
        body='\n'.join(header_lines),
    )


def load_specs(specs_dir: Path) -> list[SpecSheet]:
    sdir = Path(specs_dir)
    if not sdir.is_dir():
        raise FileNotFoundError(f'Specs directory not found: {sdir}')
    spec_files = sorted((p for p in sdir.glob('*.md') if p.name != 'README.md'), key=lambda p: p.name)
    if not spec_files:
        raise ValueError(f'No atomic spec sheets found in {sdir}.')
    specs: list[SpecSheet] = []
    seen_ids: dict[str, str] = {}
    for fpath in spec_files:
        parsed = parse_spec_sheet(fpath)
        if parsed.spec_id in seen_ids:
            raise ValueError(
                f"Duplicate spec ID '{parsed.spec_id}' found in '{fpath.name}' and '{seen_ids[parsed.spec_id]}'."
            )
        seen_ids[parsed.spec_id] = fpath.name
        specs.append(parsed)
    return specs


def resolve_github_token(*, env=None, runner=None) -> str:
    env_map = env if env is not None else os.environ
    for key in ('GITHUB_TOKEN', 'GH_TOKEN'):
        val = str(env_map.get(key) or '').strip()
        if val:
            return val
    run_fn = runner or subprocess.run
    proc = run_fn(
        ['git', 'credential', 'fill'],
        input='protocol=https\nhost=github.com\n\n',
        text=True,
        capture_output=True,
        timeout=15.0,
    )
    if proc.returncode == 0:
        for line in (proc.stdout or '').splitlines():
            if line.startswith('password='):
                pw = line.split('=', 1)[1].strip()
                if pw:
                    return pw
    raise RuntimeError('missing_github_token')


def _label_color(label: str) -> str:
    digest = hashlib.sha1(label.encode('utf-8')).digest()
    return _LABEL_COLORS[digest[0] % len(_LABEL_COLORS)]


def api_json(
    method: str,
    url: str,
    token: str,
    payload=None,
    *,
    opener=urllib.request.urlopen,
    timeout: float = 30.0,
):
    headers = {
        'Accept': 'application/vnd.github+json',
        'Authorization': f'Bearer {token}',
        'User-Agent': USER_AGENT,
        'X-GitHub-Api-Version': '2022-11-28',
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace').strip()
            body = json.loads(raw) if raw else {}
            return int(getattr(resp, 'status', 200)), body
    except urllib.error.HTTPError as exc:
        err_raw = exc.read().decode('utf-8', errors='replace').strip()
        raise RuntimeError(f'GitHub API {method} {url} failed ({exc.code}): {err_raw[:300]}') from exc


def graphql(
    query: str,
    variables: dict,
    token: str,
    *,
    api_base: str = 'https://api.github.com',
    opener=urllib.request.urlopen,
) -> dict:
    url = f"{api_base.rstrip('/')}/graphql"
    _, res = api_json(
        'POST',
        url,
        token,
        payload={'query': query, 'variables': variables},
        opener=opener,
    )
    if isinstance(res, dict) and res.get('errors'):
        raise RuntimeError(f"GitHub GraphQL error: {res['errors'][0].get('message', res['errors'])}")
    return res.get('data') or {}


def _fetch_paginated(url_template: str, token: str, *, opener=urllib.request.urlopen) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        sep = '&' if '?' in url_template else '?'
        url = f'{url_template}{sep}per_page=100&page={page}'
        _, batch = api_json('GET', url, token, opener=opener)
        if not isinstance(batch, list) or not batch:
            break
        items.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return items


def sync_to_github(
    specs: list[SpecSheet],
    *,
    owner: str,
    repo: str,
    project_number: int = 0,
    project_title: str = DEFAULT_PROJECT_TITLE,
    skip_project: bool = False,
    token: str,
    api_base: str = 'https://api.github.com',
    opener=urllib.request.urlopen,
) -> dict:
    api_root = api_base.rstrip('/')

    # 1. Ensure labels exist
    existing_labels = {
        str(lbl.get('name') or ''): lbl
        for lbl in _fetch_paginated(f'{api_root}/repos/{repo}/labels', token, opener=opener)
    }
    wanted_labels = sorted({lbl for s in specs for lbl in s.labels})
    created_labels = 0
    for lbl in wanted_labels:
        if lbl not in existing_labels:
            api_json(
                'POST',
                f'{api_root}/repos/{repo}/labels',
                token,
                payload={'name': lbl, 'color': _label_color(lbl)},
                opener=opener,
            )
            created_labels += 1

    # 2. Ensure milestones exist
    existing_ms = {
        str(m.get('title') or ''): int(m['number'])
        for m in _fetch_paginated(f'{api_root}/repos/{repo}/milestones?state=all', token, opener=opener)
        if m.get('title') and m.get('number')
    }
    created_milestones = 0
    for ms_title in sorted({s.milestone for s in specs}):
        if ms_title not in existing_ms:
            _, created = api_json(
                'POST',
                f'{api_root}/repos/{repo}/milestones',
                token,
                payload={'title': ms_title},
                opener=opener,
            )
            existing_ms[ms_title] = int(created['number'])
            created_milestones += 1

    # 3. Fetch & sync issues idempotently
    raw_issues = _fetch_paginated(f'{api_root}/repos/{repo}/issues?state=all', token, opener=opener)
    by_id: dict[str, dict] = {}
    by_exact_title: dict[str, dict] = {}
    for iss in raw_issues:
        if 'pull_request' in iss:
            continue
        t = str(iss.get('title') or '')
        by_exact_title[t] = iss
        m = re.match(r'^\[([A-Za-z0-9-]+)\]\s+', t)
        if m:
            by_id[m.group(1)] = iss

    created_issues = 0
    updated_issues = 0
    unchanged_issues = 0
    synced: list[tuple[SpecSheet, dict]] = []

    for spec in specs:
        ms_num = existing_ms[spec.milestone]
        existing = by_id.get(spec.spec_id) or by_exact_title.get(spec.issue_title)
        if not existing:
            _, iss_obj = api_json(
                'POST',
                f'{api_root}/repos/{repo}/issues',
                token,
                payload={
                    'title': spec.issue_title,
                    'body': spec.body,
                    'milestone': ms_num,
                    'labels': list(spec.labels),
                },
                opener=opener,
            )
            created_issues += 1
            if spec.target_state == 'closed':
                _, iss_obj = api_json(
                    'PATCH',
                    f"{api_root}/repos/{repo}/issues/{iss_obj['number']}",
                    token,
                    payload={'state': 'closed'},
                    opener=opener,
                )
            synced.append((spec, iss_obj))
            continue

        cur_labels = sorted(str(l.get('name') or '') for l in (existing.get('labels') or []) if l.get('name'))
        cur_ms_num = (existing.get('milestone') or {}).get('number')
        needs_patch = (
            str(existing.get('title') or '') != spec.issue_title
            or str(existing.get('body') or '') != spec.body
            or str(existing.get('state') or 'open') != spec.target_state
            or cur_ms_num != ms_num
            or not set(spec.labels).issubset(set(cur_labels))
        )
        if needs_patch:
            merged_labels = sorted(set(cur_labels) | set(spec.labels))
            _, iss_obj = api_json(
                'PATCH',
                f"{api_root}/repos/{repo}/issues/{existing['number']}",
                token,
                payload={
                    'title': spec.issue_title,
                    'body': spec.body,
                    'state': spec.target_state,
                    'milestone': ms_num,
                    'labels': merged_labels,
                },
                opener=opener,
            )
            updated_issues += 1
            synced.append((spec, iss_obj))
        else:
            unchanged_issues += 1
            synced.append((spec, existing))

    # 4. Sync GitHub Projects v2
    proj_added = 0
    proj_status_updated = 0
    resolved_project_num = project_number
    if not skip_project:
        user_data = graphql(
            '''query($owner: String!) {
              user(login: $owner) {
                id
                projectsV2(first: 20) {
                  nodes { id number title }
                }
              }
            }''',
            {'owner': owner},
            token,
            api_base=api_root,
            opener=opener,
        )
        user_obj = user_data.get('user') or {}
        owner_id = user_obj.get('id')
        nodes = (user_obj.get('projectsV2') or {}).get('nodes') or []
        proj_node = None
        if project_number > 0:
            proj_node = next((p for p in nodes if int(p.get('number') or 0) == project_number), None)
        else:
            proj_node = next((p for p in nodes if str(p.get('title') or '').lower() == project_title.lower()), None)

        if proj_node is None:
            if not owner_id:
                raise RuntimeError(f"Could not resolve GitHub owner node ID for '{owner}'.")
            created_p = graphql(
                '''mutation($ownerId: ID!, $title: String!) {
                  createProjectV2(input: {ownerId: $ownerId, title: $title}) {
                    projectV2 { id number title }
                  }
                }''',
                {'ownerId': owner_id, 'title': project_title},
                token,
                api_base=api_root,
                opener=opener,
            )
            proj_node = (created_p.get('createProjectV2') or {}).get('projectV2')

        project_id = proj_node['id']
        resolved_project_num = int(proj_node.get('number') or project_number or 0)

        # Fetch Status field & all existing items
        status_field_id = ''
        status_options: dict[str, str] = {}
        item_by_url: dict[str, tuple[str, str]] = {}
        cursor = None
        while True:
            pdata = graphql(
                '''query($projectId: ID!, $after: String) {
                  node(id: $projectId) {
                    ... on ProjectV2 {
                      fields(first: 30) {
                        nodes {
                          ... on ProjectV2SingleSelectField {
                            id
                            name
                            options { id name }
                          }
                        }
                      }
                      items(first: 100, after: $after) {
                        pageInfo { hasNextPage endCursor }
                        nodes {
                          id
                          content {
                            ... on Issue { url id }
                          }
                          fieldValueByName(name: "Status") {
                            ... on ProjectV2ItemFieldSingleSelectValue {
                              optionId
                            }
                          }
                        }
                      }
                    }
                  }
                }''',
                {'projectId': project_id, 'after': cursor},
                token,
                api_base=api_root,
                opener=opener,
            )
            node_obj = pdata.get('node') or {}
            if not status_field_id:
                for fld in (node_obj.get('fields') or {}).get('nodes') or []:
                    if fld.get('name') == 'Status' and fld.get('options'):
                        status_field_id = fld['id']
                        for opt in fld['options']:
                            status_options[str(opt['name']).lower()] = opt['id']
                        break
            items_conn = node_obj.get('items') or {}
            for it in items_conn.get('nodes') or []:
                c_url = str((it.get('content') or {}).get('url') or '')
                cur_opt = str((it.get('fieldValueByName') or {}).get('optionId') or '')
                if c_url:
                    item_by_url[c_url] = (it['id'], cur_opt)
            page_info = items_conn.get('pageInfo') or {}
            if page_info.get('hasNextPage') and page_info.get('endCursor'):
                cursor = page_info['endCursor']
            else:
                break

        for spec, iss_obj in synced:
            html_url = str(iss_obj.get('html_url') or '')
            node_id = str(iss_obj.get('node_id') or '')
            if not html_url or not node_id:
                continue
            existing_entry = item_by_url.get(html_url)
            if existing_entry is None:
                added = graphql(
                    '''mutation($projectId: ID!, $contentId: ID!) {
                      addProjectV2ItemById(input: {projectId: $projectId, contentId: $contentId}) {
                        item { id }
                      }
                    }''',
                    {'projectId': project_id, 'contentId': node_id},
                    token,
                    api_base=api_root,
                    opener=opener,
                )
                item_id = ((added.get('addProjectV2ItemById') or {}).get('item') or {}).get('id', '')
                cur_opt = ''
                if item_id:
                    proj_added += 1
            else:
                item_id, cur_opt = existing_entry

            target_opt = status_options.get(spec.project_status.lower(), '')
            if item_id and status_field_id and target_opt and cur_opt != target_opt:
                graphql(
                    '''mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
                      updateProjectV2ItemFieldValue(input: {
                        projectId: $projectId,
                        itemId: $itemId,
                        fieldId: $fieldId,
                        value: { singleSelectOptionId: $optionId }
                      }) {
                        projectV2Item { id }
                      }
                    }''',
                    {
                        'projectId': project_id,
                        'itemId': item_id,
                        'fieldId': status_field_id,
                        'optionId': target_opt,
                    },
                    token,
                    api_base=api_root,
                    opener=opener,
                )
                proj_status_updated += 1

    return {
        'ok': True,
        'repo': repo,
        'project_number': resolved_project_num,
        'specs_total': len(specs),
        'created_labels': created_labels,
        'created_milestones': created_milestones,
        'created_issues': created_issues,
        'updated_issues': updated_issues,
        'unchanged_issues': unchanged_issues,
        'project_added': proj_added,
        'project_status_updated': proj_status_updated,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Sync docs/specs/*.md idempotently to GitHub Issues and Projects v2.')
    parser.add_argument('--owner', default=DEFAULT_OWNER)
    parser.add_argument('--repo', default=DEFAULT_REPO)
    parser.add_argument('--project-number', type=int, default=0)
    parser.add_argument('--project-title', default=DEFAULT_PROJECT_TITLE)
    parser.add_argument('--specs-dir', default=str(ROOT / 'docs' / 'specs'))
    parser.add_argument('--skip-project', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)

    specs = load_specs(Path(args.specs_dir))
    if args.dry_run:
        print(
            f"[DRY-RUN] Validated {len(specs)} atomic spec sheets from {args.specs_dir} "
            f"-> Repo: {args.repo} (Project #{args.project_number} '{args.project_title}')"
        )
        for s in specs:
            lbls = ','.join(s.labels)
            print(
                f' - {s.issue_title} | state={s.target_state} | board={s.project_status} '
                f'| milestone={s.milestone} | labels=[{lbls}]'
            )
        return 0

    token = resolve_github_token()
    summary = sync_to_github(
        specs,
        owner=args.owner,
        repo=args.repo,
        project_number=args.project_number,
        project_title=args.project_title,
        skip_project=bool(args.skip_project),
        token=token,
    )
    print(
        f"Synced {summary['specs_total']} specs to {summary['repo']} (Project #{summary['project_number']}): "
        f"issues(+{summary['created_issues']} created, {summary['updated_issues']} updated, {summary['unchanged_issues']} unchanged), "
        f"project(+{summary['project_added']} added, {summary['project_status_updated']} status-updated)."
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
