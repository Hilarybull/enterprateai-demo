import {expect,test} from '@playwright/test';
import {stubApi} from './stub.js';
test.describe.configure({mode:'parallel'});
test.setTimeout(180000);

async function chat(page, card) {
  const messages=[{role:'user',content:'Prepare this for review'}, {role:'assistant',content:'Your work is ready to review.',cards:[card]}];
  await page.route(url=>url.origin==='http://api.test' && /\/businesses\/A\/agent\/chats(?:\/|$)/.test(url.pathname),route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/chats')) return route.fulfill({json:{items:[{id:'lifecycle',at:new Date().toISOString()}]}});
    if(route.request().method()==='PUT') return route.fulfill({json:{id:'lifecycle'}});
    // Deliberately retain the old saved card: reopening must use server truth.
    return route.fulfill({json:{id:'lifecycle',messages}});
  });
}
async function scrollAndReopen(page, check) {
  for(const delta of [-1600,1600,-900,900]) {await page.mouse.wheel(0,delta); await check();}
  await page.reload(); await check();
  await page.goto('/dashboard'); await page.goto('/agent'); await check();
}

for(const kind of ['quotation','invoice','contract','receipt','proposal','purchase_order','credit_note','business_plan','idea_validation']) {
  test(`${kind}: approve, scroll, reload and reopen never repeats a completed approval`,async({page})=>{
    await stubApi(page);
    let completed=false,decisions=0;
    const draft=['business_plan','idea_validation'].includes(kind);
    const preview={found:true,kind,title:`Lifecycle ${kind}`,text:'Review this saved draft',editable:true};
    const item={title:preview.title,open:true,...(draft?{draft_id:'draft-1'}:{run_id:'run-1',approval_id:'approval-1'})};
    await chat(page,{type:'preview',item,preview});
    await page.route('**/agent/chat/preview?**',route=>route.fulfill({json:completed?{found:false,editable:false}:preview}));
    await page.route('**/workflow-runs/run-1/approvals/approval-1/approve',route=>{completed=true;decisions++;return route.fulfill({json:{status:'approved'}});});
    await page.route('**/agent-drafts/draft-1/decide',route=>{completed=true;decisions++;return route.fulfill({json:{status:'accepted'}});});
    await page.goto('/agent');
    const previewCard=page.locator('[data-card="preview"]').last();
    const approve=previewCard.locator('[data-approve]');
    await expect(approve).toBeEnabled().catch(async error=>{console.log((await page.locator('body').innerText()).slice(-6000));throw error;}); await approve.click();
    const check=async()=>{
      await expect(page.locator('[data-card="preview"]').last()).toBeVisible({timeout:30000});
      await expect(page.locator('[data-card="preview"] [data-approve]:enabled')).toHaveCount(0);
    };
    await check(); await scrollAndReopen(page,check);
    expect(decisions).toBe(1);
  });
}

for(const topic of ['funding','launch']) for(const width of [390,1440]) {
  test(`${topic} bulk approval survives the full chat lifecycle at ${width}px`,async({page})=>{
    await stubApi(page); await page.setViewportSize({width,height:900});
    let done=false,decisions=0;
    const card={type:'readiness_tasks',topic,case_id:'case-1',revision:1,score:60,title:'Readiness review',
      approval_token:'initial',bulk_approved:false,drafts:[{path:'purpose',label:'Purpose',value:'Equipment'}],items:[]};
    const current=()=>({...card,revision:done?2:1,score:done?70:60,approval_token:done?'saved':'initial',bulk_approved:done,drafts:done?[]:card.drafts});
    await chat(page,card);
    await page.route(`**/agent/readiness-items/${topic}/case-1`,route=>route.fulfill({json:current()}));
    await page.route(`**/agent/readiness-items/${topic}/case-1/approve-all`,route=>{done=true;decisions++;return route.fulfill({json:{message:'Approval saved.',card:current()}});});
    await page.goto('/agent');
    const approve=()=>page.getByRole('button',{name:'Adopt and approve all',exact:true}).last();
    await expect(approve()).toBeEnabled(); await approve().click();
    const check=async()=>{await expect(approve()).toBeDisabled({timeout:30000});};
    await check(); await scrollAndReopen(page,check);
    expect(decisions).toBe(1);
    await expect(page.getByText('This button becomes available when new or changed items need approval.')).toHaveCount(0);
  });
}
