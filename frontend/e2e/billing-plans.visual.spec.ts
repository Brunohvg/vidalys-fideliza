import {expect,test,type Page} from "@playwright/test";

/* Assinatura do lojista. O que mais importa aqui é a tela não mentir:
   enquanto a cobrança é Pix conferido à mão, ela diz isso; e escolher plano
   não desbloqueia loja em atraso. */

const tenant={id:"9f3e1a2b-5555-4b3c-8d4e-5f6a7b8c9d0e",name:"Loja Plano",slug:"loja-plano",
  status:"active",role:"owner",platform:"nuvemshop"};
const json=(body:unknown)=>({status:200,contentType:"application/json",body:JSON.stringify(body)});

const PLANS=[{code:"start",name:"Start",price_cents:7900,max_participants:300},
  {code:"pro",name:"Pro",price_cents:14900,max_participants:1500},
  {code:"max",name:"Max",price_cents:29900,max_participants:null}];

const view=(sub:unknown,over:unknown=null)=>({plans:PLANS,trial_days:14,subscription:sub,
  over_plan_limit:over,payment:{automatic:false,how:"pix_manual"}});

const NONE={plan:null,state:null,grants_allowed:true,blockers:[]};
const LATE={plan:{code:"pro",name:"Pro",price_cents:14900,max_participants:1500},
  provider:"manual",state:"past_due",state_label:"Em atraso",trial_ends_at:null,period_end:null,
  grants_allowed:false,
  blockers:["Assinatura em atraso: o clube não concede crédito novo até a regularização."]};

async function merchant(page:Page,body:unknown,onChoose?:(d:unknown)=>void){
  await page.context().addCookies([{name:"csrftoken",value:"t",domain:"127.0.0.1",path:"/"}]);
  await page.route("**/api/v1/auth/session/",r=>r.fulfill(json(
    {authenticated:true,user:{username:"qa",display_name:"QA"},tenants:[tenant]})));
  await page.route("**/api/v1/tenants/**/billing/plans/",r=>r.fulfill(json(body)));
  await page.route("**/api/v1/tenants/**/billing/choose/",r=>{
    onChoose?.(r.request().postDataJSON());
    return r.fulfill(json({subscription:NONE,payment:{automatic:false,how:"pix_manual"}}));});
}

const open=async(page:Page,width:number)=>{
  await page.goto("/app/visao-geral");
  if(width<=1020)await page.getByRole("button",{name:"Abrir menu"}).click();
  await page.locator("#portal-sidebar").getByRole("button",{name:/^Assinatura/}).click();
};

for(const width of [390,1440]){
  test("Os três planos e o aviso de Pix em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:width===390?844:900});
    await merchant(page,view(NONE));
    await open(page,width);
    await expect(page.getByRole("heading",{name:"Seu plano"})).toBeVisible();
    await expect(page.getByText("Pix conferido à mão")).toBeVisible();
    await expect(page.getByText("R$ 79,00")).toBeVisible();
    await expect(page.getByText("Participantes ilimitados")).toBeVisible();
    await expect(page.getByText("14 dias de teste, sem cartão")).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("assinatura-"+width+".png"),fullPage:true});
  });
}

test("Escolher um plano manda só o código do plano",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  let sent:unknown=null;
  await merchant(page,view(NONE),d=>{sent=d;});
  await open(page,1440);
  await page.getByRole("button",{name:"Escolher este plano"}).first().click();
  await expect.poll(()=>sent).toEqual({plan_code:"start"});
  await expect(page.getByText("Vamos te enviar o Pix")).toBeVisible();
});

test("Loja em atraso vê o bloqueio e a garantia para a cliente",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,view(LATE));
  await open(page,1440);
  await expect(page.getByText("Crédito novo pausado")).toBeVisible();
  await expect(page.getByText("o que elas já ganharam vai até o fim",{exact:false})).toBeVisible();
});

test("Acima do teto avisa sem bloquear",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,view(NONE,{active:420,limit:300,over:120}));
  await open(page,1440);
  await expect(page.getByText("120 acima")).toBeVisible();
  await expect(page.getByText("Nada foi bloqueado")).toBeVisible();
});
