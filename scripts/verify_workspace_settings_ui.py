"""Offline Chromium interaction checks using existing local React dependencies."""
import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
VENDOR=Path.home()/'.kiro/crew/apps/ai-video-maker/data/remotion/node_modules'


def vendor(name):
    imports={'react':{},'scheduler':{},'react-dom':{'react':'react'},'react-dom-client':{'react':'react','react-dom':'react-dom','scheduler':'scheduler'}}[name]
    package='react-dom' if name=='react-dom-client' else name
    code=(VENDOR/package/'cjs'/(name+'.production.js')).read_text()
    prefix=''.join('import dep'+str(i)+' from "/'+module+'.mjs";\n' for i,module in enumerate(imports.values()))
    mapping='{'+','.join(json.dumps(key)+':dep'+str(i) for i,key in enumerate(imports))+'}'
    return prefix+'const module={exports:{}};const exports=module.exports;const require=name=>('+mapping+')[name];\n'+code+'\nexport default module.exports;\n'+('export const {useState,useEffect,useRef}=module.exports;' if name=='react' else '')


async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch()
        page=await browser.new_page(viewport={'width':1100,'height':850});errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        async def route(request):
            path=request.request.url.split('fixture.invalid',1)[-1]
            if path=='/':
                content='''<!doctype html><div id="root"></div><script type="importmap">{"imports":{"react":"/react.mjs"}}</script><script type="module">
import React from '/react.mjs';import client from '/react-dom-client.mjs';import Controls from '/update-controls.mjs';
const root=client.createRoot(document.getElementById('root'));
window.state={phase:'completed',last_successful_until:'2026-10-19T00:00:00Z',settings:{history_months:12,code_dfd:false,analyzed_history_months:12},schedule:{enabled:false,cron_expr:'0 3 * * *',timezone:'UTC'}};
window.calls=[];const api=async(path,body)=>{if(body){window.calls.push(body);if(body.action==='settings'){window.state.settings={...body,analyzed_history_months:12,pending_history_change:body.history_months!==12};return window.state.settings}}return window.state};
window.mount=(path='/jobs/example')=>root.render(React.createElement(Controls,{path,api}));window.mount();</script>'''
            elif path.removesuffix('.mjs').lstrip('/') in ('react','react-dom','react-dom-client','scheduler'):content=vendor(path.removesuffix('.mjs').lstrip('/'))
            else:content=(ROOT/'ui'/path.lstrip('/')).read_text()
            await request.fulfill(body=content,content_type='text/html' if path=='/' else 'text/javascript')
        await page.route('http://fixture.invalid/**',route)
        await page.goto('http://fixture.invalid/')
        period=page.get_by_label('Git history period (months)',exact=True)
        await period.fill('24');await page.get_by_label('Extract data-flow diagrams from code').check()
        await page.get_by_role('button',name='Save workspace settings',exact=True).click()
        await page.get_by_text('Settings saved.',exact=False).wait_for()
        assert await page.evaluate('window.calls[0]')=={'action':'settings','history_months':24,'code_dfd':True}
        assert await page.get_by_text('Published activity still covers 12 months.',exact=False).is_visible()
        await period.fill('0');await page.get_by_role('button',name='Save workspace settings',exact=True).click()
        assert await page.get_by_role('alert').inner_text()=='Choose a whole number from 1 to 120 months.'
        await page.evaluate("window.state.settings={history_months:6,code_dfd:false};window.mount('/jobs/another')")
        await page.wait_for_function("document.querySelector('[aria-label=\"Git history period (months)\"]').value==='6'")
        assert not await page.get_by_label('Extract data-flow diagrams from code').is_checked()
        await page.set_viewport_size({'width':390,'height':844})
        assert await page.get_by_role('button',name='Save workspace settings',exact=True).is_visible()
        assert not errors,errors
        await browser.close()
    return dict(status='passed',checks=['visible settings for existing workspaces','save months and DFD','pending period explanation','invalid period feedback','workspace switch resets settings','mobile controls'],browser_errors=errors)


if __name__=='__main__':print(json.dumps(asyncio.run(main()),indent=2))
