"""Bounded read-only PR evidence capture and counter-checks for review decisions.

Discussion is evidence of reasoning, never proof that a suggestion was adopted.
Historical code and the current job baseline are deliberately separate inputs.
"""
import base64
import json
import re
import time
from pathlib import Path
from urllib.parse import quote
from .common import command, capture, contained, digest, read, write, now

MAX_PRS = 10
MAX_PATHS = 8


def slug(repository):
    match = re.fullmatch(r'https://github.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?', repository)
    if not match:
        raise ValueError('PR capture requires a registered GitHub repository')
    return match[1]


def api(endpoint):
    return json.loads(command(['gh', 'api', endpoint], timeout=45))


def file_at(repo, path, commit, fetch=api):
    if not re.fullmatch(r'[0-9a-f]{40}', commit or ''):
        raise ValueError('No immutable historical commit available')
    value = fetch('repos/' + repo + '/contents/' + quote(path, safe='/') + '?ref=' + commit)
    if value.get('encoding') != 'base64' or value.get('type') != 'file' or value.get('size', 0) > 1_000_000:
        raise ValueError('Historical file unavailable or too large')
    raw = base64.b64decode(value['content'], validate=False)
    import hashlib
    if hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest() != value['sha']:
        raise ValueError('Historical Git blob mismatch')
    return dict(commit=commit, path=path, git_blob_sha=value['sha'], text=raw.decode())


def capture_prs(root, baselines, selections, fetcher=None):
    if not isinstance(selections, list) or not 1 <= len(selections) <= MAX_PRS:
        raise ValueError('Select one to ten exact PRs; no unbounded history scan')
    if len({(s['repository'], s['number']) for s in selections}) != len(selections):
        raise ValueError('Duplicate PR selection')
    snapshots = []; unavailable = []; deadline=time.monotonic()+240
    def fetch(endpoint):
        if time.monotonic()>=deadline:raise TimeoutError('PR capture time budget exhausted')
        return (fetcher or api)(endpoint)
    for selection in selections:
        repository = selection['repository']
        if repository not in baselines:
            raise ValueError('PR repository is outside the captured job')
        repo = slug(repository); number = selection['number']
        if type(number) is not int or number <= 0:
            raise ValueError('PR number must be a positive integer')
        endpoint = 'repos/' + repo + '/pulls/' + str(number)
        try:
            pr = fetch(endpoint)
            comments = fetch(endpoint + '/comments?per_page=100')
            reviews = fetch(endpoint + '/reviews?per_page=100')
            discussion = fetch('repos/' + repo + '/issues/' + str(number) + '/comments?per_page=100')
        except (RuntimeError,TimeoutError) as exc:
            unavailable.append(dict(repository=repository,number=number,reason=str(exc)));continue
        if pr.get('base', {}).get('repo', {}).get('full_name', '').casefold() != repo.casefold():
            raise ValueError('PR base repository identity mismatch')
        paths = sorted({c['path'] for c in comments})
        files = []; gaps = []
        merge = pr.get('merge_commit_sha') if pr.get('merged_at') else None
        parent = None
        if merge:
            try:
                commit_record = fetch('repos/' + repo + '/git/commits/' + merge)
                parent = commit_record['parents'][0]['sha'] if commit_record.get('parents') else None
            except (RuntimeError,TimeoutError) as exc:
                gaps.append(dict(role='merge-lineage',reason=str(exc)))
        for path in paths[:MAX_PATHS]:
            for role, commit in [('before', parent), ('merged', merge)]:
                try:
                    files.append(dict(file_at(repo, path, commit,fetch), role=role))
                except (ValueError, RuntimeError,TimeoutError) as exc:
                    gaps.append(dict(path=path, role=role, reason=str(exc)))
        value = dict(schema_version=1, repository=repository, number=number,
                     baseline_commit=baselines[repository]['commit'], captured_at=now(),
                     pr=pr, merge_first_parent=parent, comments=comments, reviews=reviews, discussion=discussion,
                     historical_files=files, gaps=gaps,
                     completeness=dict(comments=len(comments)<100, reviews=len(reviews)<100,
                                       discussion=len(discussion)<100, paths=len(paths)<=MAX_PATHS),
                     authority='Historical review evidence; merge status alone does not prove adoption. Migrated timestamps may postdate the original merge.')
        record = capture(root, json.dumps(value, sort_keys=True, ensure_ascii=False),
                         dict(source_kind='github-pr-review', repository=repository, number=number))
        snapshots.append(record)
    result = dict(schema_version=1, snapshots=snapshots, unavailable=unavailable, complete_history=False,
                  selection=selections, boundary='Exact selected PRs only, bounded first pages; no repository-wide completeness claim.')
    write(Path(root)/'outputs/practice-review-capture.json', result)
    return result


def snapshot(root, ref):
    raw = contained(root, ref['local_path']).read_bytes()
    if digest(raw) != ref['sha256']:
        raise ValueError('PR evidence snapshot changed')
    return json.loads(raw)


def candidates(root, manifest):
    out = []
    for ref in manifest['snapshots']:
        value = snapshot(root, ref)
        threads = {}
        for comment in value['comments']:
            threads.setdefault(comment.get('in_reply_to_id') or comment['id'], []).append(comment)
        for thread, comments in threads.items():
            # Capture all threads, including withdrawals and exceptions, not just normative language.
            out.append(dict(repository=value['repository'], pr_number=value['number'],
                            thread_id=thread, comments=comments, snapshot=ref,
                            merged_at=value['pr'].get('merged_at'),
                            merge_commit_sha=value['pr'].get('merge_commit_sha'),
                            baseline_commit=value['baseline_commit'], gaps=value['gaps'],
                            review_status='candidate-not-established',
                            assessment_required=['rationale', 'failure_prevented', 'adoption_in_merged_code',
                                                 'current_baseline_exceptions', 'withdrawal_or_supersession']))
    return out


def verify_comment(root,source,baselines):
    manifest=read(Path(root)/'outputs/practice-review-capture.json')
    refs=[r for r in manifest['snapshots'] if r['sha256']==source['version']]
    if len(refs)!=1:raise ValueError('No captured PR review at cited snapshot')
    value=snapshot(root,refs[0]);baseline=baselines.get(value['repository'])
    if not baseline or baseline['source_id']!=source['source_id'] or baseline['commit']!=value['baseline_commit']:raise ValueError('PR comment source/baseline mismatch')
    comments=[c for c in value['comments'] if c['html_url']==source.get('uri')]
    if len(comments)!=1 or not source.get('excerpt') or source['excerpt'] not in comments[0]['body']:raise ValueError('Exact review comment excerpt absent')
    return dict(source_id=source['source_id'],sha256=source['version'],comment_id=comments[0]['id'],evidence_kind='captured-pr-comment',verified=True)


def verify_decision(entry, root, baselines):
    """Verify provenance and changed code; semantic adoption remains a review judgement."""
    evidence = entry.get('review_evidence', {})
    value = snapshot(root, evidence['snapshot'])
    repo = entry.get('repository')
    if value['repository'] != repo or value['baseline_commit'] != baselines[repo]['commit']:
        raise ValueError('Review decision baseline/repository mismatch')
    if evidence.get('outcome') not in ('adopted', 'adopted-with-exceptions'):
        return False
    if not all(value.get('completeness', {}).get(k) for k in ('comments','reviews','discussion')):
        return False
    if not value['pr'].get('merged_at') or not value['pr'].get('merge_commit_sha'):
        return False
    comment = next((c for c in value['comments'] if c['id'] == evidence.get('comment_id')), None)
    quote_text = evidence.get('quote', '')
    if not comment or not quote_text.strip() or quote_text not in comment['body']:
        raise ValueError('Review decision quote is absent from captured comment')
    if evidence.get('uri') != comment['html_url']:
        raise ValueError('Review comment URL mismatch')
    example=entry.get('canonical_example',{})
    if example.get('repository')!=repo or example.get('path')!=comment['path']:
        raise ValueError('Current example must come from the reviewed repository and file')
    for key in ('rationale', 'failure_prevented', 'current_assessment', 'exceptions'):
        if not entry.get(key):
            raise ValueError('Review decision missing ' + key)
    # Both before and merged code must be examined; lack of a historical SHA stays uncertain.
    before = evidence['before']; after = evidence['after']
    if before['commit'] != value['merge_first_parent'] or after['commit'] != value['pr']['merge_commit_sha']:
        raise ValueError('Adoption code is not bound to the PR merge and first parent')
    if before['path'] != after['path'] or after['path'] != comment['path']:
        raise ValueError('Adoption file must match reviewed file')
    for role, excerpt in [('before', before), ('merged', after)]:
        source = next((f for f in value['historical_files'] if f['role']==role and f['path']==excerpt['path']), None)
        if not source or source['commit'] != excerpt['commit'] or not excerpt.get('excerpt'):
            raise ValueError('Missing pinned adoption evidence')
        if excerpt['excerpt'] not in source['text']:
            raise ValueError('Adoption excerpt absent from captured historical file')
    if before['excerpt'] == after['excerpt'] or after['excerpt'] in next(f['text'] for f in value['historical_files'] if f['role']=='before' and f['path']==before['path']):
        raise ValueError('Adoption must demonstrate a changed code fragment')
    if entry.get('currency') == 'enforce':
        raise ValueError('A PR-local decision cannot establish a repository-wide mandatory rule')
    return True
