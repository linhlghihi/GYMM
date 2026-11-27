const {chromium}=require("../node_modules/@playwright/test");
const {spawn}=require("child_process");
const fs=require("fs"),path=require("path"),assert=require("assert");
const root=path.resolve(__dirname,".."),out=path.join(root,".tmp","contacts-browser-"+Date.now());
fs.mkdirSync(out,{recursive:true});
const base="http://127.0.0.1:18117",password="ContactsTestOnly!2026";
const server=spawn(path.join(root,".venv/Scripts/python.exe"),["-m","uvicorn","server.main:app","--host","127.0.0.1","--port","18117"],{cwd:root,env:{...process.env,GYM_ENV:"test",GYM_DATABASE_PATH:path.join(out,"test.sqlite"),GYM_ADMIN_PASSWORD:password,GYM_ALLOWED_HOSTS:"127.0.0.1,localhost",GYM_ALLOWED_ORIGINS:base,GYM_LANDING_API_TOKEN:"t".repeat(40),GYM_TEST_JOB_INTERVAL_SECONDS:"3600"},stdio:["ignore","pipe","pipe"]});
let log="";server.stdout.on("data",d=>log+=d);server.stderr.on("data",d=>log+=d);
(async()=>{
 let browser;
 try{
  for(let i=0;i<80;i++){try{if((await fetch(base+"/api/health/live")).ok)break;}catch{}await new Promise(r=>setTimeout(r,500));}
  browser=await chromium.launch({headless:true});
  const context=await browser.newContext();
  const res=await context.request.post(base+"/api/auth/login",{headers:{Origin:base},data:{username:"admin",password}});
  assert(res.ok(),await res.text());
  const p={requestId:crypto.randomUUID(),source:"contact_form",service:"gym",name:"Khách Browser",phone:"0901234567",message:"Tư vấn thử"};
  const sent=await fetch(base+"/api/integrations/landing/contacts",{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+"t".repeat(40)},body:JSON.stringify(p)});
  assert(sent.status===201,await sent.text());
  const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
  await page.goto(base+"/contacts");
  await page.getByRole("button",{name:"Khách Browser"}).waitFor();
  const toastClose=page.locator("[data-sonner-toast] [data-close-button]");
  if(await toastClose.count()) await toastClose.first().click();
  for(const [w,h] of [[360,800],[390,844],[768,1024],[1366,768],[1440,900],[1920,1080]]){
   await page.setViewportSize({width:w,height:h});
   await page.waitForTimeout(450);
   await page.screenshot({path:path.join(out,"list-"+w+".png"),fullPage:true});
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+2);
   assert(!overflow,"page overflow "+w);
  }
  await page.setViewportSize({width:1440,height:900});
  await page.getByRole("button",{name:"Khách Browser"}).click();
  await page.getByRole("heading",{name:"Chi tiết liên hệ"}).waitFor();
  await page.getByLabel("Ghi chú tư vấn").fill("Gọi lại ngày mai");
  await page.getByRole("button",{name:"Thêm ghi chú"}).click();
  await page.getByText("Gọi lại ngày mai",{exact:true}).waitFor();
  await page.getByRole("button",{name:"Chuyển thành hội viên"}).click();
  await page.getByRole("heading",{name:"Thêm hội viên",exact:true}).waitFor();

  assert(await page.locator('input').evaluateAll(inputs=>inputs.some(i=>i.value==="Khách Browser")));
  await page.screenshot({path:path.join(out,"conversion.png"),fullPage:true});
  const phoneInput=page.locator('[role="dialog"] input[type="tel"]');
  await phoneInput.fill("0909999999");
  let confirmation=false;
  page.once("dialog",async d=>{confirmation=d.message().includes("khác so với đăng ký");await d.accept();});
  const saved=page.waitForResponse(r=>r.url().endsWith("/api/members")&&r.request().method()==="POST"&&r.ok());
  await page.locator('[role="dialog"] button[type="submit"]').click();
  await saved;
  assert(confirmation,"phone change confirmation missing");
  const contacts=await (await context.request.get(base+"/api/contacts")).json();
  assert(contacts.items[0].customerId);
  const history=await (await context.request.get(base+"/api/contacts/"+contacts.items[0].id)).json();
  assert(history.submissions[0].phone==="0901234567","original phone changed");
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({ok:true,out,viewports:6,checked:"ingest/list/detail/note/conversion-prefill/changed-phone-confirmation/conversion-save"}));
 }finally{await browser?.close();server.kill();fs.writeFileSync(path.join(out,"server.log"),log);}
})().catch(e=>{console.error(e);process.exitCode=1});
