"""Browser-only adaptation of the pinned upstream CDP transport and link helpers."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

from vendor import wechat_official as upstream


class BrowserAccessError(RuntimeError):
    def __init__(self,state,message):
        super().__init__(message)
        self.state=state


def browser_path(choice='auto', supplied=None):
    if supplied:
        path=Path(supplied).expanduser()
        if not path.is_file():raise ValueError('Browser executable does not exist')
        return str(path.resolve())
    system=platform.system()
    if system=='Windows':return upstream.find_browser(choice)
    names=['edge','chrome'] if choice=='auto' else [choice]
    mac={'edge':'Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
         'chrome':'Google Chrome.app/Contents/MacOS/Google Chrome'}
    for name in names:
        if system=='Darwin':
            for root in (Path('/Applications'),Path.home()/'Applications'):
                path=root/mac[name]
                if path.is_file():return str(path)
        else:
            for executable in ({'edge':['microsoft-edge','microsoft-edge-stable'],
                                'chrome':['google-chrome','google-chrome-stable','chromium']}[name]):
                found=shutil.which(executable)
                if found:return found
    raise ValueError('No Edge/Chrome found; provide --browser-path')


def profile_path():
    if platform.system()=='Windows':root=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'Codex'
    elif platform.system()=='Darwin':root=Path.home()/'Library/Application Support/Codex'
    else:root=Path.home()/'.local/share/codex'
    return root/'wechat-brand-weekly-weread-profile'


class Browser:
    def __init__(self,args,directory):
        headless=getattr(args,'headless',True)
        if headless and args.cdp_port is not None:
            raise ValueError('Background mode uses its own headless browser. An existing CDP endpoint requires explicit --headed debug mode.')
        runtime=upstream.RuntimeConfig(browser=args.browser,browser_path=browser_path(args.browser,args.browser_path),
            profile=Path(args.profile).expanduser() if args.profile else profile_path(),cdp_port=args.cdp_port,
            keep_browser=args.keep_browser,headless=headless,timeout=args.timeout,
            login_timeout=args.login_timeout,delay_min=1.5,delay_max=3.0)
        runtime.validate()
        self.manager=upstream.BrowserManager(runtime)
        self.runtime=runtime
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.page=None
        self.target=None
        self.details={}

    async def __aenter__(self):
        try:
            try:
                port=await asyncio.to_thread(self.manager.start)
            except (Exception,SystemExit) as exc:
                raise BrowserAccessError('browser_start_failed',
                    '浏览器启动/本机调试连接受阻，尚未检查微信读书登录态；'
                    '请检查浏览器路径、专用目录写入权限，以及执行环境的浏览器子进程和本机连接权限。'
                    '这不表示缺少微信读书客户端，具体底层原因仍需本机原始日志确认。'
                    f' 原始启动错误：{type(exc).__name__}: {exc}') from exc
            ws=upstream.get_or_create_page_ws(port,force_new=True)
            self.page=upstream.CdpPage(ws,timeout=self.runtime.timeout)
            await self.page.__aenter__()
            info=await self.page.call('Target.getTargetInfo')
            self.target=info['result']['targetInfo']['targetId']
            version=(await self.page.call('Browser.getVersion'))['result']
            self.details=dict(mode='headless' if self.runtime.headless else 'headed',
                              product=version.get('product',''),userAgent=version.get('userAgent',''))
            return self
        except BaseException:
            await self.__aexit__(None,None,None)
            raise

    async def session_state(self):
        return await self.page.eval('(() => {'+VISIBLE_JS+r"""
              const shelf=[...document.querySelectorAll('a,button,span,div')].some(el=>visible(el)&&text(el)==='我的书架');
              const avatar=[...document.querySelectorAll('.wr_avatar_img')].some(visible);
              const login=[...document.querySelectorAll('a,button')].some(el=>visible(el)&&['登录','微信登录'].includes(text(el)));
              const gate=[...document.querySelectorAll('#js_verify,.weui-msg__title,.weui-msg__desc,.page_msg .text_area')].map(text).join(' ');
              return {authenticated:shelf&&avatar&&!login,loggedOut:login,
                risk:/访问频繁|操作频繁|环境异常|异常访问|操作过于频繁/.test(gate),
                verification:/验证码|滑块验证|请完成验证|安全验证|验证后继续/.test(gate),gate:gate.slice(0,400)};
            })()""")

    async def wait_for_session(self):
        started=time.monotonic()
        deadline=started+min(self.runtime.timeout,10)
        state={}
        while time.monotonic()<deadline:
            state=await self.session_state()
            if state.get('risk'):
                raise BrowserAccessError('risk_control',state.get('gate') or 'WeRead is rate-limited; collection stopped.')
            if state.get('verification'):
                raise BrowserAccessError('verification_required','WeRead requires manual verification; collection paused without opening a login window.')
            if state.get('authenticated'):return state
            # SSR can briefly show a logged-out header before account hydration.
            if state.get('loggedOut') and time.monotonic()-started>=5:return state
            await asyncio.sleep(.3)
        return state

    async def login(self):
        """Check the existing session only. Collection never opens login UI."""
        await self.page.navigate('https://weread.qq.com/')
        state=await self.wait_for_session()
        if state.get('authenticated'):return
        if state.get('loggedOut'):
            raise BrowserAccessError('login_required','微信读书需要登录，采集已暂停。准备好后运行 weekly.py login（同一 --profile），完成登录再恢复原任务。')
        raise BrowserAccessError('session_unknown','Could not confirm the rendered WeRead login state. Check the connection; no visible browser fallback was started.')

    async def login_interactive(self):
        """Visible QR login is available only through the explicit login command."""
        if self.runtime.headless:
            raise ValueError('Interactive login requires explicit visible login mode')
        await self.page.navigate('https://weread.qq.com/')
        if (await self.wait_for_session()).get('authenticated'):return
        bundle=SimpleNamespace(run_dir=self.directory,diagnostics_dir=self.directory/'diagnostics')
        bundle.diagnostics_dir.mkdir(exist_ok=True)
        try:
            await upstream.ensure_login(self.page,bundle,self.runtime.login_timeout)
        except upstream.LoginTimeoutError:
            # Login may finish while the upstream helper is still waiting for a QR
            # modal. Confirm the rendered account actions before accepting it.
            for _ in range(6):
                if (await self.session_state()).get('authenticated'):return
                await asyncio.sleep(.5)
            raise

    async def __aexit__(self,*_):
        try:
            if self.page:
                if not self.manager.started and self.target:
                    try:await self.page.call('Target.closeTarget',{'targetId':self.target})
                    except Exception:pass
                await self.page.__aexit__(None,None,None)
        finally:
            await self.manager.close()


VISIBLE_JS = r"""
const visible = el => !!el && el.getClientRects().length > 0 &&
  getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden';
const text = el => visible(el) ? (el.innerText || '').trim() : '';
const selected = el => {
  const marker = node => node && (node.getAttribute('aria-selected') === 'true' ||
    node.getAttribute('aria-pressed') === 'true' ||
    /(^|[\s_-])(active|selected|current|checked)([\s_-]|$)/i.test(String(node.className || '')));
  return !!(marker(el) || (el.parentElement?.children.length === 1 && marker(el.parentElement)));
};
"""


async def search_state(page):
    return await page.eval('(() => {'+VISIBLE_JS+r"""
      const allItems = [...document.querySelectorAll('.search_list_item')];
      const rendered = allItems.filter(visible);
      // WeRead also inserts encyclopedia answers into the article-shaped list.
      // Exclude only that observed, explicit type; unexpected missing sources
      // still fail validation rather than silently dropping an article.
      const encyclopedia = rendered.filter(item =>
        /[-－—]\s*百科$/.test(text(item.querySelector('.article__title-text'))) &&
        !text(item.querySelector('.source__title')));
      const items = rendered.filter(item=>!encyclopedia.includes(item));
      let outside = document.body?.innerText || '';
      for (const item of rendered) outside = outside.replace(text(item), '');
      const firstTop = items.length ? Math.max(80,items[0].getBoundingClientRect().top) : 340;
      const labels = ['文章','最新','按时间排序','时间排序','按发布时间','相关性','默认排序'];
      const controls = [...document.querySelectorAll('a,button,[role="tab"],span,div')]
        .filter(el => visible(el) && labels.includes(text(el)) &&
          el.getBoundingClientRect().top >= 0 && el.getBoundingClientRect().top < Math.min(firstTop,360) &&
          ![...el.children].some(child => visible(child) && text(child) === text(el)))
        .map(el => ({label:text(el),selected:selected(el),tag:el.tagName,role:el.getAttribute('role') || ''}));
      return {url:location.href,title:document.title,controls,
        nonArticleCards:encyclopedia.map(item=>({type:'encyclopedia',title:text(item.querySelector('.article__title-text'))})),
        queries:[...document.querySelectorAll('input')].filter(visible).map(el=>el.value),
        cards:items.map(item => {
          const pick = selector=>text(item.querySelector(selector));
          return {idx:allItems.indexOf(item),title:pick('.article__title-text'),snippet:pick('.article__desc').slice(0,700),
            account:pick('.source__title'),date_raw:pick('.source__text.date'),
            direct_url:item.querySelector('a[href*="mp.weixin.qq.com"]')?.href || ''};
        }),
        empty:/暂无搜索结果|没有搜索结果|暂无相关|没有找到|未找到相关|暂无内容/.test(outside),
        end:/暂无更多内容|没有更多了|已显示全部结果|已经到底了/.test(outside),
        gate:outside.slice(0,1800),
        login:/扫码登录|微信登录|登录后查看|请先登录/.test(outside),
        verification:/验证码|滑块验证|请完成验证|安全验证|验证后继续/.test(outside),
        risk:/访问频繁|操作频繁|环境异常|异常访问|操作过于频繁/.test(outside)};
    })()""")


async def click_label(page,label):
    return await page.eval('(() => {'+VISIBLE_JS+r"""
      const label=LABEL;
      const items=[...document.querySelectorAll('.search_list_item')].filter(visible);
      const top=items.length?Math.max(80,items[0].getBoundingClientRect().top):340;
      const nodes=[...document.querySelectorAll('a,button,[role="tab"],span,div')].filter(el =>
        visible(el) && text(el) === label && el.getBoundingClientRect().top >= 0 &&
        el.getBoundingClientRect().top < Math.min(top,360) &&
        ![...el.children].some(child=>visible(child)&&text(child)===label));
      if(nodes.length!==1)return {clicked:false,matches:nodes.length};
      nodes[0].click();return {clicked:true,matches:1};
    })()""".replace('LABEL',json.dumps(label,ensure_ascii=False)))


async def configure_sort(page,state):
    article=[v for v in state['controls'] if v['label']=='文章']
    if len(article)==1 and not article[0]['selected']:
        await click_label(page,'文章')
        await asyncio.sleep(.35)
        state=await search_state(page)
    choices=('最新','按时间排序','时间排序','按发布时间')
    for label in choices:
        available=[v for v in state['controls'] if v['label']==label]
        if len(available)==1:
            if not available[0]['selected']:
                result=await click_label(page,label)
                if not result['clicked']:continue
                await asyncio.sleep(.45)
                state=await search_state(page)
            confirmed=any(v['label']==label and v['selected'] for v in state['controls'])
            return state,dict(state='verified_latest' if confirmed else 'clicked_unconfirmed',label=label,
                              evidence=state['controls'])
    # A missing widget is not replaced by a local sort flag or an invented route.
    return state,dict(state='unavailable',label='',evidence=state['controls'])


async def scroll_once(page):
    await page.eval('(() => {'+VISIBLE_JS+r"""
      const last=[...document.querySelectorAll('.search_list_item')].filter(visible).at(-1);
      if(last) last.scrollIntoView({block:'end',behavior:'instant'});
      let parent=last?.parentElement;
      while(parent && parent!==document.body) {
        if(parent.scrollHeight>parent.clientHeight && /auto|scroll/.test(getComputedStyle(parent).overflowY)) {
          parent.scrollBy(0,Math.max(100,parent.clientHeight*.65));parent.dispatchEvent(new Event('scroll'));return;
        }
        parent=parent.parentElement;
      }
      window.scrollBy(0,Math.max(100,window.innerHeight*.65));window.dispatchEvent(new Event('scroll'));
    })()""")


async def header(page,with_context=False):
    return await page.eval('(() => {'+VISIBLE_JS+r"""
      const pick=selectors=>{
        for(const selector of selectors){const value=text(document.querySelector(selector));if(value)return value;}
        return '';
      };
      const rawDate=pick(['#publish_time','#js_time']) ||
        [...document.querySelectorAll('.rich_media_meta_text')].map(text).find(t=>/20\d{2}[年/.-]\d{1,2}[月/.-]\d{1,2}/.test(t)) || '';
      const title=pick(['#activity-name','.rich_media_title','h1']);
      const account=pick(['#js_name','.profile_nickname','.rich_media_meta_nickname']);
      const gate=pick(['#js_verify','.weui-msg__title','.weui_msg_title','.weui-msg__desc','.weui_msg_desc','.page_msg .text_area']);
      return {url:location.href,title,account,date_raw:rawDate,gate,
        fallback:(!title || !account) ? text(document.body).slice(0,1200) : '',
        excerpt:CONTEXT ? pick(['#js_content','.rich_media_content','article']).slice(0,1800) : ''};
    })()""".replace('CONTEXT','true' if with_context else 'false'))
