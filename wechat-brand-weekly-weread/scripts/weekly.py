#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets==16.1", "openpyxl==3.1.5", "et-xmlfile==2.0.0"]
# ///
"""WeRead brand-weekly workflow. Browser commands run only when explicitly invoked."""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import os
import random
import re
import signal
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from weekly_dates import DATE_POLICY, classify_date
from weekly_data import (atomic, candidate_digest, date_bounds, export, finish, identity,
                         import_decisions, instant, load_run, normalized, now, prepare,
                         reconcile, time_relation)

STOP = False


class StopRun(RuntimeError):
    pass


class AccessGate(RuntimeError):
    def __init__(self,state,message):
        super().__init__(message)
        self.state=state


class RunLock:
    def __init__(self,path):self.path=Path(str(path)+'.lock');self.handle=None
    def __enter__(self):
        self.handle=self.path.open('a+b');self.handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                if not self.path.stat().st_size:self.handle.write(b'0');self.handle.flush();self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.handle.close();raise ValueError('Another worker is writing this run')
        return self
    def __exit__(self,*_):
        if self.handle:
            if os.name=='nt':
                import msvcrt
                self.handle.seek(0);msvcrt.locking(self.handle.fileno(),msvcrt.LK_UNLCK,1)
            self.handle.close()


def cid_for(card):
    return identity([normalized(card['title']),normalized(card['account']),normalized(card['date_raw'])])


def fingerprint(card):
    return [card.get(k,'') for k in ('title','account','date_raw')]


def text_key(value):
    return ''.join(c.casefold() for c in normalized(value) if c.isalnum())


class Worker:
    def __init__(self,args,run):
        self.args=args;self.run=run;self.path=Path(args.run).resolve()
        self.directory=self.path.parent/(self.path.stem+'-weread')
        self.directory.mkdir(exist_ok=True)
        self.evidence=self.directory/'evidence';self.evidence.mkdir(exist_ok=True)
        self.started=time.monotonic();self.deadline=self.started+args.max_seconds
        self.run['collectionEndedAt']=None
        if not self.run['collectionStartedAt']:self.run['collectionStartedAt']=now()
        self.stage_start=now();self.sequence=0

    def save(self):atomic(self.path,self.run)

    def check(self):
        if STOP or (self.directory/'STOP').exists():raise StopRun('Stopped; checkpoints saved. Remove STOP before resuming.')
        if time.monotonic()>self.deadline:raise StopRun('Worker time budget exhausted; remaining projects are unfinished.')

    def evidence_json(self,kind,payload):
        self.sequence+=1
        path=self.evidence/f'{time.time_ns()}-{self.sequence}-{kind}.json'
        atomic(path,payload)
        return str(path)

    async def diagnostic(self,page,kind):
        path=self.evidence/f'{time.time_ns()}-{kind}.png'
        try:await page.screenshot(path);return str(path)
        except Exception:return ''

    def queue(self):
        projects=[]
        for p in self.run['projects']:
            if p['status']=='invalid_project':continue
            candidates=[self.run['candidates'][cid] for cid in p['scan']['candidateIds'] if self.run['candidates'][cid]['needsReview']]
            projects.append(dict(id=p['id'],project=p['project'],candidateDigest=candidate_digest(self.run,p),
                coverageComplete=p['scan'].get('coverageComplete',False),stopReason=p['scan'].get('stopReason',''),
                sort=p['scan'].get('sort',{}),filterScreenshot=p['scan'].get('filterScreenshot',''),candidates=candidates))
        path=self.directory/'review-queue.json'
        atomic(path,dict(run=str(self.path),window=self.run['window'],sourceType=self.run['sourceType'],projects=projects))
        return str(path)

    @staticmethod
    def check_state(state):
        if state.get('risk'):raise AccessGate('risk_control',state.get('gate','')[:400])
        if state.get('verification'):
            raise AccessGate('verification_required','页面需要人工验证，采集已暂停，不自动打开可见窗口。')
        if state.get('login') and not state.get('cards'):raise AccessGate('login_required','Search page requires normal login; rerun after resolving it.')

    def incomplete_recent_card(self,card,at=None):
        if card.get('title') and card.get('account'):return False
        relation=classify_date(card.get('date_raw',''),at or now(),self.run['window'],captured=True)
        return relation not in ('old','future')

    async def open_query(self,browser,project):
        from weekly_browser import search_state,configure_sort,upstream
        page=browser.page
        await asyncio.sleep(random.uniform(1.5,3.0))
        self.check()
        await page.navigate(upstream.search_url(project['project']))
        deadline=min(self.deadline,time.monotonic()+min(self.args.timeout,18))
        previous=None;stable=0
        while time.monotonic()<deadline:
            self.check()
            state=await search_state(page)
            self.check_state(state)
            if state['cards']:
                signature=[fingerprint(c) for c in state['cards']]
                stable=stable+1 if signature==previous else 0;previous=signature
                if stable>=1:break
            elif state['empty'] or state['end']:break
            await asyncio.sleep(.3)
        else:raise ValueError('No stable result cards or explicit visible empty state appeared')
        if state['cards'] and any(self.incomplete_recent_card(c) for c in state['cards']):
            raise ValueError('Article card selectors changed; missing title/source')
        state,sort=await configure_sort(page,state)
        self.check_state(state)
        # Allow the rendered list to settle after a visible sort/tab action.
        prior=None
        for _ in range(6):
            await asyncio.sleep(.4);self.check()
            state=await search_state(page);self.check_state(state)
            signature=[fingerprint(c) for c in state['cards']]
            if signature and signature==prior:break
            if (state['empty'] or state['end']) and not state['cards']:break
            prior=signature
        if sort['label'] and any(v['label']==sort['label'] and v['selected'] for v in state['controls']):
            sort.update(state='verified_latest',evidence=state['controls'])
        # A fixed search route comes from the pinned upstream, not a guessed API endpoint.
        query_key=text_key(project['project'])
        if not any(query_key in text_key(v) for v in state.get('queries',[])) and query_key not in text_key(unquote(state['url'])):
            raise ValueError('Current search query cannot be confirmed from the displayed input/page address')
        return state,sort

    async def scan_project(self,browser,project):
        from weekly_browser import search_state,scroll_once,upstream
        page=browser.page;scan=project['scan']
        scan.update(state='running',coverageComplete=False,issues=[],stopReason='')
        state,sort=await self.open_query(browser,project)
        scan['sort']=sort
        scan['filterScreenshot']=await self.diagnostic(page,project['id']+'-filters')
        scan['searchAddress']=state['url']
        scan['articleCardsObserved']=bool(state['cards'])
        deadline=min(self.deadline,time.monotonic()+self.args.query_seconds)
        seen=set();ordered=True;order_known=True;previous_bounds=None;tail=[];stagnant=0;coverage_gap=False
        scan.setdefault('candidateIds',[])
        for round_number in range(self.args.max_scrolls+1):
            self.check();self.check_state(state)
            if time.monotonic()>deadline:
                scan['stopReason']='每项目时间预算已到，未确认查完。';break
            # Newly appended cards can appear before their source text finishes
            # rendering. Wait briefly, then keep a concrete diagnostic on failure.
            for _ in range(6):
                if not any(self.incomplete_recent_card(c) for c in state['cards']):break
                await asyncio.sleep(.4);self.check()
                state=await search_state(page);self.check_state(state)
            cards=state['cards'];observed_at=now()
            if cards and any(self.incomplete_recent_card(card,observed_at) for card in cards):
                scan['lastEvidence']=self.evidence_json(project['id']+'-incomplete-card',state)
                raise ValueError('Missing title/source in a newly loaded card; coverage not confirmed')
            pending_urls=[];current={};new_after_capture=False
            for card in cards:
                cid=cid_for(card);current[card['idx']]=(cid,card)
                if cid not in scan['candidateIds']:scan['candidateIds'].append(cid)
                existing=self.run['candidates'].get(cid)
                # A repeated card retains its first observation, even across project searches.
                stamp=existing['observedAt'] if existing else observed_at
                date_raw=existing['date_raw'] if existing else card['date_raw']
                bounds=date_bounds(date_raw,stamp)
                relation=time_relation(bounds,self.run['window'],stamp)
                if not existing:
                    existing=dict(id=cid,title=card['title'],account=card['account'],date_raw=card['date_raw'],
                        snippet=card['snippet'],dateBounds=bounds,observedAt=observed_at,datePolicy=DATE_POLICY,
                        needsReview=relation not in ('old','future'),initialDateRelation=relation,
                        matchedProjects=[],url='',urlState='not_requested')
                    self.run['candidates'][cid]=existing
                if project['id'] not in existing['matchedProjects']:existing['matchedProjects'].append(project['id'])
                if existing['needsReview'] and existing['urlState']!='ok':pending_urls.append(card['idx'])
                if cid not in seen:
                    seen.add(cid)
                    if not bounds or relation=='conflict':order_known=False
                    elif previous_bounds and instant(bounds['start'])>instant(previous_bounds['end']):ordered=False
                    if bounds:previous_bounds=bounds
                    tail.append(relation)
                    tail=tail[-3:]
            # URL extraction only for potentially recent/unknown-date cards.
            if pending_urls:
                urls=await upstream.extract_urls(page,pending_urls,self.args.batch_size)
                after=await search_state(page);self.check_state(after)
                before_ids={cid_for(c) for c in cards};after_ids={cid_for(c) for c in after['cards']}
                if before_ids and after_ids and not before_ids.intersection(after_ids):coverage_gap=True
                new_after_capture=bool(after_ids-seen)
                by_index={c['idx']:c for c in after['cards']}
                for index in pending_urls:
                    cid,card=current[index];candidate=self.run['candidates'][cid]
                    if index not in by_index or fingerprint(by_index[index])!=fingerprint(card):
                        candidate.update(urlState='card_changed',urlError='Card changed during URL capture; not assigning a guessed link')
                        continue
                    url=urls.get(index,'');canonical,key,valid=upstream.canonicalize_url(url)
                    candidate.update(url=url if valid else '',canonicalUrl=canonical if valid else '',
                                     canonicalId=key if valid else '',urlState='ok' if valid else 'missing',
                                     urlError='' if valid else 'No actual article URL captured')
                state=after
            path=self.evidence_json(project['id']+'-list',dict(observedAt=observed_at,state=state,sort=sort))
            scan['lastEvidence']=path;scan['observedCandidates']=len(scan['candidateIds'])
            self.save()
            if new_after_capture:
                # Process newly rendered rows before another scroll can replace them.
                continue
            if state['empty'] and not state['cards']:
                scan.update(coverageComplete=not seen,stopReason='页面明确显示没有相关搜索结果。' if not seen else '已观察结果后页面变为空状态，需复核。');break
            if state['end']:
                scan.update(coverageComplete=not coverage_gap,stopReason='当前网页明确显示列表结束。' if not coverage_gap else '列表结束，但虚拟卡片切换存在未确认的覆盖缺口。');break
            if sort['state']=='verified_latest' and ordered and order_known and not coverage_gap and len(tail)==3 and all(v=='old' for v in tail):
                scan.update(coverageComplete=True,stopReason='页面已确认最新排序，日期有序，连续三条的保守日期上界均早于时间窗口。');break
            if round_number==self.args.max_scrolls:
                scan['stopReason']='滚动保护预算已到，不能据此认定查完。';break
            before=set(cid_for(c) for c in state['cards'])
            await scroll_once(page)
            changed=False
            for _ in range(6):
                await asyncio.sleep(.3);self.check()
                state=await search_state(page);self.check_state(state)
                after_ids={cid_for(c) for c in state['cards']}
                if before and after_ids and not before.intersection(after_ids):coverage_gap=True
                if state['end'] or after_ids-before:
                    changed=True;break
            stagnant=0 if changed else stagnant+1
            if stagnant>=2:
                scan['stopReason']='连续两次滚动未增加卡片且无明确结束提示，覆盖未完成。';break
        if not scan['coverageComplete'] and not scan.get('stopReason'):
            scan['stopReason']='滚动保护预算已到，覆盖未完成。'
        scan.update(state='complete' if scan['coverageComplete'] else 'partial',checkedAt=now(),
                    dateOrderObserved=ordered,dateOrderKnown=order_known,possibleVirtualListGap=coverage_gap)
        if not scan['coverageComplete']:scan['issues']=[scan['stopReason']]
        self.save()

    async def scan(self,browser):
        await browser.login()
        for project in self.run['projects']:
            self.check()
            if project['status']=='invalid_project':continue
            if project['scan'].get('coverageComplete') and project['id'] not in self.args.retry_project:continue
            print(json.dumps({'stage':'search','project':project['project']},ensure_ascii=False),flush=True)
            try:await self.scan_project(browser,project)
            except AccessGate as e:
                project['scan'].update(state=e.state,coverageComplete=False,issues=[str(e)],stopReason=str(e))
                project['scan']['diagnostic']=await self.diagnostic(browser.page,project['id']+'-'+e.state)
                self.save();raise
            except StopRun:raise
            except Exception as e:
                project['scan'].update(state='error',coverageComplete=False,issues=[str(e)],stopReason=str(e))
                project['scan']['diagnostic']=await self.diagnostic(browser.page,project['id']+'-error')
            self.save()
            print(json.dumps({'project':project['project'],'coverageComplete':project['scan']['coverageComplete'],
                              'observed':len(project['scan']['candidateIds'])},ensure_ascii=False),flush=True)
        reconcile(self.run);self.save()
        print(json.dumps({'next':'Review queue and import decisions','queue':self.queue()},ensure_ascii=False),flush=True)

    async def verify_candidate(self,browser,candidate,context=False):
        from weekly_browser import header,upstream
        if candidate['urlState']!='ok':
            return dict(state='missing_url',reason=candidate.get('urlError','No article URL'),observedAt=now())
        page=browser.page
        await page.navigate(candidate['url'])
        deadline=min(self.deadline,time.monotonic()+self.args.timeout)
        data=None
        while time.monotonic()<deadline:
            self.check();data=await header(page,context)
            gate=data.get('gate','') or (data.get('fallback','') if not data.get('title') else '')
            if re.search('访问频繁|操作频繁|环境异常|异常访问|操作过于频繁',gate):raise AccessGate('risk_control',gate[:400])
            if re.search('验证码|滑块验证|请完成验证|安全验证|验证后继续',gate):
                raise AccessGate('verification_required','文章页面需要人工验证，采集已暂停：'+gate[:300])
            if data.get('title') and data.get('account') and data.get('date_raw'):break
            if gate and re.search('已被删除|已过期|请在微信|内容无法查看|参数错误',gate):
                return dict(state='unavailable',reason=gate[:400],observedAt=now())
            await asyncio.sleep(.3)
        else:return dict(state='metadata_missing',reason='Article title/account/date did not appear',observedAt=now())
        title_ratio=difflib.SequenceMatcher(None,text_key(candidate['title']),text_key(data['title'])).ratio()
        if title_ratio<.90 or text_key(candidate['account'])!=text_key(data['account']):
            return dict(state='identity_mismatch',reason='Visible article title/source differs from search card; manual review needed',
                        observedAt=now(),header=data)
        canonical,key,valid=upstream.canonicalize_url(data['url'])
        if not valid:return dict(state='invalid_url',reason='Final address is not an actual mp.weixin.qq.com article',observedAt=now())
        observed_at=now()
        bounds=date_bounds(data['date_raw'],observed_at)
        evidence=self.evidence_json(candidate['id']+'-header',data)
        relation=time_relation(bounds,self.run['window'],candidate.get('observedAt') or observed_at)
        base=dict(observedAt=observed_at,evidence=evidence,header=data)
        if relation=='conflict':
            return dict(base,state='date_uncertain',reason='精确发布时间晚于卡片首次读取时间，请核实日期和时区。')
        if relation in ('old','future'):
            return dict(base,state='outside_window',reason='Actual publication date lies outside this run window')
        if relation!='inside' or not bounds or bounds['precision']=='relative':
            return dict(base,state='date_uncertain',reason='Visible publication date cannot confirm the exact 168-hour boundary')
        published=(bounds['start'][:10] if bounds['precision'].startswith('day') else bounds['start'])
        # Preserve the real link obtained from the search card once the article
        # page confirms the same identity. Navigation can append temporary tokens.
        share_url=candidate['url'] if candidate.get('canonicalId')==key else data['url']
        article=dict(title=data['title'],sourceName=data['account'],url=share_url,canonicalUrl=canonical,canonicalId=key,
                     publishedAt=published,publishedRaw=data['date_raw'],dateBounds=bounds,metadataVerified=True,collectedAt=now(),
                     verificationEvidence='正常网页可见标题、来源与实际发布时间已核对；当前文章地址已取得；'+evidence)
        return dict(base,state='verified',article=article)

    async def verify(self,browser):
        from weekly_browser import upstream
        ids=[];context_ids=set()
        for project in self.run['projects']:
            if project['status']=='invalid_project':continue
            decision=self.run['decisions'].get(project['id'])
            if not decision or decision['candidateDigest']!=candidate_digest(self.run,project):
                raise ValueError('Import current decisions before verifying articles')
            for cid,choice in decision['items'].items():
                if choice['action']=='needs_context':context_ids.add(cid)
                if choice['action'] in ('include','needs_context') and cid not in ids:ids.append(cid)
        # The current run alone may reuse a confirmed article, never a prior report.
        cache={self.run['candidates'][cid].get('canonicalId'):obs for cid,obs in self.run['observations'].items()
               if obs.get('state') in ('verified','outside_window') and self.run['candidates'].get(cid,{}).get('canonicalId')}
        for index,cid in enumerate(ids,1):
            self.check();candidate=self.run['candidates'][cid];previous=self.run['observations'].get(cid,{})
            context=cid in context_ids
            if previous.get('state') in ('verified','outside_window') and (not context or previous.get('header',{}).get('excerpt')):continue
            reused=cache.get(candidate.get('canonicalId'))
            if reused and (not context or reused.get('header',{}).get('excerpt')):
                self.run['observations'][cid]=dict(reused,reusedWithinRun=True);self.save();continue
            print(json.dumps({'stage':'verify','index':index,'total':len(ids),'title':candidate['title']},ensure_ascii=False),flush=True)
            try:
                observation=await self.verify_candidate(browser,candidate,context)
            except AccessGate as e:
                self.run['observations'][cid]=dict(state=e.state,reason=str(e),observedAt=now())
                self.run['observations'][cid]['diagnostic']=await self.diagnostic(browser.page,cid+'-'+e.state)
                self.save();raise
            except StopRun:raise
            except Exception as e:
                observation=dict(state='error',reason=str(e),observedAt=now())
            if observation['state'] not in ('verified','outside_window'):
                observation['diagnostic']=await self.diagnostic(browser.page,cid+'-verify')
            self.run['observations'][cid]=observation
            if observation['state'] in ('verified','outside_window') and candidate.get('canonicalId'):
                cache[candidate['canonicalId']]=observation
            reconcile(self.run);self.save()
            if index<len(ids):await asyncio.sleep(random.uniform(1.5,3.0))
        reconcile(self.run);self.save()
        print(json.dumps({'next':'Resolve remaining issues/context decisions, then finish',
                          'projects':[{k:p[k] for k in ('project','status','reason')} for p in self.run['projects']]},ensure_ascii=False),flush=True)

    def close(self):
        self.run['timing']['workers'].append(dict(stage=self.args.command,startedAt=self.stage_start,
                                                endedAt=now(),seconds=round(time.monotonic()-self.started,3),
                                                browserMode='headless' if self.args.headless else 'headed'))
        reconcile(self.run);self.save();self.queue()


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    prep=sub.add_parser('prepare',help='Read the actual Excel project column; no browser')
    prep.add_argument('input');prep.add_argument('run');prep.add_argument('--sheet',default='Sheet1');prep.add_argument('--column',default='项目')
    scope=prep.add_mutually_exclusive_group();scope.add_argument('--limit',type=int,default=5);scope.add_argument('--all',action='store_true')
    prep.add_argument('--offset',type=int,default=0,help='Skip this many unique valid projects before selecting the requested limit')
    prep.add_argument('--at',help='Fixed timezone-aware collection-window reference')
    for name in ('scan','verify','login'):
        cmd=sub.add_parser(name)
        if name!='login':cmd.add_argument('run')
        else:cmd.add_argument('--output-dir',help='Local directory for login QR and diagnostics')
        cmd.add_argument('--browser',choices=('auto','edge','chrome'),default='auto');cmd.add_argument('--browser-path')
        cmd.add_argument('--profile');cmd.add_argument('--cdp-port',type=int);cmd.add_argument('--keep-browser',action='store_true')
        if name=='login':cmd.set_defaults(headless=False)
        else:
            mode=cmd.add_mutually_exclusive_group()
            mode.add_argument('--headless',dest='headless',action='store_true',help='Background browser (default)')
            mode.add_argument('--headed',dest='headless',action='store_false',help='Explicitly show a browser for debugging')
            cmd.set_defaults(headless=True)
        cmd.add_argument('--login-timeout',type=float,default=180)
        cmd.add_argument('--timeout',type=float,default=30);cmd.add_argument('--max-seconds',type=float,default=900)
        cmd.add_argument('--query-seconds',type=float,default=120);cmd.add_argument('--max-scrolls',type=int,default=1000)
        cmd.add_argument('--batch-size',type=int,default=20)
        cmd.add_argument('--retry-project',action='append',default=[],help='Rescan this prepared project id; review decisions must then be refreshed')
    decisions=sub.add_parser('decisions');decisions.add_argument('run');decisions.add_argument('input')
    end=sub.add_parser('finish');end.add_argument('run');end.add_argument('--partial',action='store_true')
    out=sub.add_parser('export');out.add_argument('run');out.add_argument('output');out.add_argument('--partial',action='store_true')
    status=sub.add_parser('status');status.add_argument('run')
    return p


async def browser_command(args,run):
    from weekly_browser import Browser, BrowserAccessError
    if min(args.timeout,args.max_seconds,args.query_seconds)<=0 or args.max_scrolls<1 or args.batch_size<1:
        raise ValueError('Timeout and batch/scroll settings must be positive')
    worker=Worker(args,run)
    try:
        async with Browser(args,worker.directory) as browser:
            run['events'].append(dict(at=now(),stage=args.command,event='browser_started',**browser.details))
            worker.save()
            if args.command=='scan':await worker.scan(browser)
            else:await worker.verify(browser)
    except BaseException as e:
        run['events'].append(dict(at=now(),stage=args.command,state=getattr(e,'state','error'),error=f'{type(e).__name__}: {e}'))
        if isinstance(e,BrowserAccessError) or type(e).__name__=='LoginTimeoutError':
            state=getattr(e,'state','login_required')
            for project in run['projects']:
                if project['status']!='invalid_project' and not project['scan'].get('coverageComplete'):
                    project['scan'].update(state=state,coverageComplete=False,issues=[str(e)],stopReason=str(e))
        raise
    finally:worker.close()


async def login_command(args):
    from weekly_browser import Browser
    directory=Path(args.output_dir).resolve() if args.output_dir else Path.cwd()/'work'/'weread-login'
    async with Browser(args,directory) as browser:
        await browser.login_interactive()
        print(json.dumps({'state':'authenticated','profile':str(browser.runtime.profile),
                          'next':'Resume the original scan/verify command; collection defaults to headless.'},ensure_ascii=False))


def main():
    args=parser().parse_args()
    if args.command=='login':
        asyncio.run(login_command(args));return 0
    if args.command=='prepare':
        if args.limit is not None and args.limit<1:raise ValueError('Limit must be positive')
        if args.offset<0:raise ValueError('Offset must be non-negative')
        run=prepare(args.input,args.run,args.sheet,args.column,None if args.all else args.limit,args.at,args.offset)
        print(json.dumps({'run':str(Path(args.run).resolve()),'projects':[p['project'] for p in run['projects']],
                          'window':run['window']},ensure_ascii=False));return 0
    path=Path(args.run).resolve()
    with RunLock(path):
        run=load_run(path)
        if args.command in ('scan','verify'):
            asyncio.run(browser_command(args,run))
            complete=(all(p['status']=='invalid_project' or p['scan'].get('coverageComplete') for p in run['projects'])
                      if args.command=='scan' else all(p['status'] in ('complete','no_recent_data','invalid_project') for p in run['projects']))
            return 0 if complete else 2
        if args.command=='decisions':import_decisions(run,args.input);atomic(path,run)
        elif args.command=='finish':finish(run,args.partial);atomic(path,run)
        elif args.command=='export':
            result=export(run,args.output,args.partial)
            run['timing']['exportedAt']=now();atomic(path,run)
            print(json.dumps(result,ensure_ascii=False));return 0
        print(json.dumps({'run':str(path),'collectionEndedAt':run['collectionEndedAt'],
                          'timing':run['timing'],'projects':[{k:p[k] for k in ('project','status','reason')} for p in run['projects']]},ensure_ascii=False))
    return 0


if __name__=='__main__':
    def stop(*_):
        global STOP
        STOP=True
    signal.signal(signal.SIGINT,stop);signal.signal(signal.SIGTERM,stop)
    try:sys.exit(main())
    except (Exception,KeyboardInterrupt) as exc:
        state=getattr(exc,'state','')
        interactive=state in ('login_required','verification_required')
        print(json.dumps({'error':f'{type(exc).__name__}: {exc}','state':state or 'error',
                          'checkpointPreserved':True,'requiresUserAction':interactive,
                          'nextAction':'Run the dedicated login command with the same profile when ready; then resume.' if state=='login_required'
                          else 'Resolve normal site verification manually before resuming.' if state=='verification_required'
                          else 'Check the browser startup error and local process/connection permissions. Login has not been checked; preserve this run and do not retry automatically.' if state=='browser_start_failed' else ''},ensure_ascii=False),file=sys.stderr)
        sys.exit(3 if state in ('login_required','verification_required','risk_control') else 2)
