import {test,expect} from '@playwright/test'
test('mode persists and is sent with text questions',async({page})=>{
 await page.route('**/api/**',route=>{
 const path=new URL(route.request().url()).pathname
 if(path==='/api/health')return route.fulfill({json:{ok:true,db:true,ollama:true,chunks:20}})
 if(path==='/api/chats')return route.fulfill({json:route.request().method()==='POST'?{id:'c',title:'Чат'}:[]})
 if(path==='/api/chat'){
 expect(route.request().postDataJSON().mode).toBe('model')
 return route.fulfill({json:{answer:'Привет!',sources:[],userMessage:{id:'u',role:'user',text:'Привет'},assistantMessage:{id:'a',role:'assistant',text:'Привет!',meta:{mode:'model'}}}})
 }
 return route.fulfill({json:{messages:[]}})
 })
 await page.goto('/')
 await page.locator('section:not([hidden])').getByRole('button',{name:'Обычная модель',exact:true}).click()
 await page.reload()
 await expect(page.locator('section:not([hidden])').getByRole('button',{name:'Обычная модель',exact:true})).toHaveAttribute('aria-pressed','true')
 await page.getByRole('textbox',{name:'Вопрос',exact:true}).fill('Привет')
 await page.getByRole('button',{name:'Отправить вопрос',exact:true}).click()
 await expect(page.getByText('Привет!',{exact:true})).toBeVisible()
 await page.getByRole('button',{name:/Голос Спросить голосом/}).click()
 await expect(page.locator('section:not([hidden])').getByRole('button',{name:'Обычная модель',exact:true})).toHaveAttribute('aria-pressed','true')
})
