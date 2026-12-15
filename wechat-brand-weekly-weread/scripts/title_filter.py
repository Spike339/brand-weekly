"""Keep titles containing the project name and remove obvious advertisements offline."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from title_rules import advertisement_reason, project_in_title, rejection


def clean_payload(original: dict) -> tuple[dict, list[dict]]:
    result = deepcopy(original)
    removed = []
    for project in result['projects']:
        kept = []
        for article in project['articles']:
            decision = rejection(project['project'], article['title'])
            if decision:
                kind, reason = decision
                removed.append(dict(article, project=project['project'], reason=reason, removalKind=kind))
            else:
                kept.append(article)
        project['articles'] = kept
        if not kept and project.get('status') == 'complete':
            project['status'] = 'no_kept_titles'
            project['reason'] = '近7天有搜索结果，按“标题包含项目名＋剔除明显广告”筛选后暂无保留文章。'
    # Source collection time and the fixed search window deliberately stay intact.
    result['mode'] = 'search_list_title_filtered'
    result['titleFilter'] = dict(
        version=4,requireProjectInTitle=True,filterProductSpecs=True,
        scope='标题须包含对应项目名（区分相邻英文和数字编号），再剔除明显广告；不打开正文，不以地名或泛品类替代项目名。',
        appliedAt=datetime.now(timezone(timedelta(hours=8))).replace(microsecond=0).isoformat(),
        inputArticleRows=sum(len(p['articles']) for p in original['projects']),
        removedArticleRows=len(removed),removedUniqueLinks=len({a['url'] for a in removed}),
        removedTitleMismatchRows=sum(a['removalKind']=='title_mismatch' for a in removed),
        removedAdRows=sum(a['removalKind']=='advertisement' for a in removed),
        reasons=dict(Counter(a['reason'].split('：')[0] for a in removed)))
    result['stats']['articleRows'] = sum(len(p['articles']) for p in result['projects'])
    # Canonical identities were already deduplicated within each source project.
    from urllib.parse import parse_qs, urlparse
    def link_id(url):
        parsed=urlparse(url);query=parse_qs(parsed.query)
        if all(k in query for k in ('__biz','mid','idx')):
            return tuple(query[k][0] for k in ('__biz','mid','idx'))
        return url
    result['stats']['uniqueArticles'] = len({link_id(a['url']) for p in result['projects'] for a in p['articles']})
    result['stats']['titleFilteredEmptyProjects'] = sum(p['status']=='no_kept_titles' for p in result['projects'])
    result['stats']['removedAdRows'] = result['titleFilter']['removedAdRows']
    result['stats']['removedTitleMismatchRows'] = result['titleFilter']['removedTitleMismatchRows']
    result['stats']['removedFilterRows'] = len(removed)
    return result, removed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if args.input.resolve()==args.output.resolve() or args.output.exists():
        parser.error('Use a new output path; preserve the original collected list.')
    result,removed=clean_payload(json.loads(args.input.read_text(encoding='utf-8')))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    journal=args.output.with_name(args.output.stem+'-removed.json')
    journal.write_text(json.dumps(removed,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(output=str(args.output),filter=result['titleFilter'],stats=result['stats']),ensure_ascii=False))


if __name__=='__main__':
    main()
