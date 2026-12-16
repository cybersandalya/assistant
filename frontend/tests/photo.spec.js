import { test, expect } from '@playwright/test'
test('photo upload displays saved image and object counts',async({page})=>{
 await page.route('**/api/**',route=>{
 const path=new URL(route.request().url()).pathname
 if(path==='/api/health')return route.fulfill({json:{ok:true,db:true,ollama:true,chunks:20}})
 if(path==='/api/chats')return route.fulfill({json:route.request().method()==='POST'?{id:'photo1',kind:'photo',title:'Фото'}:[]})
 if(path==='/api/vision')return route.fulfill({json:{answer:'На фото: кошка — 3.',counts:{кошка:3},userMessage:{id:'u',role:'user',text:'Что на фото?',imageUrl:'/test.png',meta:{}},assistantMessage:{id:'a',role:'assistant',text:'На фото: кошка — 3.',meta:{counts:{кошка:3}}}}})
 return route.fulfill({json:{messages:[]}})
 })
 await page.goto('/')
 await page.getByRole('button',{name:/Фото Что на картинке/}).click()
 await expect(page.getByRole('button',{name:'Отправить',exact:true})).toBeDisabled()
 await page.getByLabel('Изображение', { exact: true }).setInputFiles({name:'cat.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aL1sAAAAASUVORK5CYII=','base64')})
 await page.getByRole('button',{name:'Отправить',exact:true}).click()
 await expect(page.getByText('3 × кошка')).toBeVisible()
 await expect(page.getByAltText('Прикреплённое изображение')).toBeVisible()
})
