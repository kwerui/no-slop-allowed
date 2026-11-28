import {test,expect} from '@playwright/test';
import {readFile} from 'node:fs/promises';
const fixture=async name=>JSON.parse(await readFile(new URL('../../public/sample/'+name+'.json',import.meta.url)));

test('simple responsive composer with no engineering controls',async({page})=>{
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 for(const width of [1440,390,320]){
  await page.setViewportSize({width,height:900});
  for(const theme of ['light','dark']){
   await page.emulateMedia({colorScheme:theme});await page.goto('/');
   await expect(page.getByRole('heading',{name:'What would you like to create?'})).toBeVisible();
   await expect(page.getByRole('button')).toHaveCount(3);
   await expect(page.getByRole('button',{name:'Save idea'})).toBeVisible();
   await expect(page.locator('nav')).toHaveCount(0);
   await expect(page.locator('body')).not.toContainText(/\b(artifacts?|backend|JSON|QC|core|candidate|policy|import|score|API)\b/i);
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
   await page.screenshot({path:`docs/screenshots/${width}-composer-${theme}.png`,fullPage:true,animations:'disabled'});
  }
 }
 expect(errors).toEqual([]);
});
test('idea, optional settings and references save without pretending to generate',async({page})=>{
 await page.goto('/');await page.getByLabel('Your idea',{exact:true}).fill('A calm film for a new running shoe.');
 await page.getByText('Video options',{exact:true}).click();
 await page.getByLabel('Format',{exact:true}).selectOption('9:16');
 await page.getByLabel('Length',{exact:true}).selectOption('15');
 await page.getByLabel('Product link',{exact:false}).fill('https://example.com/shoe');
 await page.locator('#reference-files').setInputFiles({name:'reference.png',mimeType:'image/png',buffer:Buffer.from('test-reference')});
 await expect(page.getByRole('button',{name:'Remove reference.png'})).toBeVisible();
 await page.getByRole('button',{name:'Remove reference.png'}).click();
 await expect(page.locator('.attachment')).toHaveCount(0);
 await page.getByRole('button',{name:'Save idea'}).click();
 await expect(page.locator('#idea-form .feedback')).toBeVisible();
 await expect(page.getByRole('button',{name:'Saved',exact:true})).toBeDisabled();
 await expect(page.getByText('Creating…',{exact:true})).toHaveCount(0);
 await page.reload();await expect(page.getByLabel('Your idea',{exact:true})).toHaveValue('A calm film for a new running shoe.');
 await page.getByText('Video options',{exact:true}).click();
 await expect(page.getByLabel('Format',{exact:true})).toHaveValue('9:16');
 await expect(page.getByLabel('Product link',{exact:false})).toHaveValue('https://example.com/shoe');
});
test('working and failure states only follow an actual creator operation',async({page})=>{
 await page.goto('/');
 await page.evaluate(async()=>{const product=await import('/src/product.js');product.connectCreator(()=>new Promise((resolve,reject)=>{window.rejectCreation=reject;}));});
 await page.getByLabel('Your idea',{exact:true}).fill('A film about a good morning.');
 await page.getByRole('button',{name:'Create video',exact:true}).click();
 await expect(page.getByRole('button',{name:'Creating…',exact:true})).toBeDisabled();
 await page.evaluate(()=>window.rejectCreation(new Error('Internal failure that should never be displayed')));
 await expect(page.locator('#idea-form .feedback')).toBeVisible();
 await expect(page.locator('body')).not.toContainText('Internal failure');
 await expect(page.getByRole('button',{name:'Create video',exact:true})).toBeEnabled();
 await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'});
 await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
 expect(await page.locator('.primary').evaluate(element=>getComputedStyle(element).transitionDuration)).toBe('0s');
});
