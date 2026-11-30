import {expect,test} from '@playwright/test';
import {stubApi} from './stub.js';
test.setTimeout(120000);

for(const goal of ['pricing','customers','risks']) {
  test(`${goal} enters the main chat and continues there`,async({page})=>{
    await stubApi(page);
    const requests=[];
    await page.route('**/agent/requests',route=>{
      requests.push(route.request().postDataJSON());
      return route.fulfill({json:{kind:'answer',conversational:true,message:'I am using your saved business information. We can continue this check here.'}});
    });
    await page.goto(`/check/${goal}`);
    await expect(page).toHaveURL(/\/agent(?:\?|$)/,{timeout:30000});
    await expect(page.getByText('I am using your saved business information. We can continue this check here.')).toBeVisible({timeout:30000});
    await page.getByLabel('Message',{exact:true}).fill('Use my saved figures');
    await page.getByRole('button',{name:'Send',exact:true}).click();
    await expect.poll(()=>requests.length).toBe(2);
    await expect(page).toHaveURL(/\/agent(?:\?|$)/);
  });
}
