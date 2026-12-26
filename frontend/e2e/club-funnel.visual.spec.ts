import {expect,test,type Page} from "@playwright/test";

/* O bloco que abre Meu clube. Existe porque a tela mostrava integração verde e
   resultado zero ao mesmo tempo, sem nunca ligar as duas coisas: dava para ver
   "Pedidos do site chegando sozinhos ✓" e concluir que estava funcionando. */

const tenant={id:"7c2d5a1e-4444-4b3c-8d4e-5f6a7b8c9d0e",name:"Loja Funil",slug:"loja-funil",
  status:"active",role:"owner",platform:"nuvemshop"};
const json=(body:unknown)=>({status:200,contentType:"application/json",body:JSON.stringify(body)});

const GAP={days:30,orders_arrived:207,sales_recorded:116,credited:0,missed:116,members_active:2,
  headline:"116 pedido(s) chegaram e 116 não geraram crédito: quem comprou ainda não é do clube.",
  blocked:[{state:"awaiting_member",count:116,reason:"quem comprou ainda não é do clube",
    what_to_do:"Convide no site e no e-mail de pós-venda: crédito antigo entra sozinho quando a pessoa adere."}]};
const EMPTY={days:30,orders_arrived:0,sales_recorded:0,credited:0,missed:0,members_active:0,
  headline:"Nenhum pedido chegou neste período.",blocked:[]};

const results=(funnel:unknown)=>({days:30,program:{mode:"points"},members_active:2,purchases:0,
  revenue_cents:0,buyers:0,came_back:0,issued:301,used:0,expired:0,reversed:0,discount_cents:0,
  pulled_revenue_cents:0,cost_bps:null,open:{pending:0,available:301,reserved:0},months:[],
  counter:{sales:0,with_member:0,member_cents:0,other_cents:0},causal_claim:false,funnel});

async function merchant(page:Page,funnel:unknown,{down=false}={}){
  await page.route("**/api/v1/auth/session/",r=>r.fulfill(json(
    {authenticated:true,user:{username:"qa",display_name:"QA"},tenants:[tenant]})));
  await page.route("**/api/v1/tenants/**/loyalty/results/**",r=>down
    ? r.fulfill({status:503,contentType:"application/json",body:"{}"})
    : r.fulfill(json(results(funnel))));
}

const open=async(page:Page,width:number)=>{
  await page.goto("/app/visao-geral");
  if(width<=1020)await page.getByRole("button",{name:"Abrir menu"}).click();
  await page.locator("#portal-sidebar").getByRole("button",{name:/^Meu clube/}).click();
};

test("O lojista lê o resultado antes de qualquer configuração",async({page},info)=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,GAP);
  await open(page,1440);
  await expect(page.getByText("não geraram crédito")).toBeVisible();
  await expect(page.getByText("Convide no site")).toBeVisible();
  // O bloco vem ANTES das abas. Configuração sem resultado otimiza o que já está certo.
  const banner=await page.locator(".cf").boundingBox();
  const tabs=await page.locator(".vf-tabs").boundingBox();
  expect(banner!.y).toBeLessThan(tabs!.y);
  await page.screenshot({path:info.outputPath("clube-funil-1440.png"),fullPage:false});
});

test("Em 390px o bloco cabe na tela",async({page},info)=>{
  await page.setViewportSize({width:390,height:844});
  await merchant(page,GAP);
  await open(page,390);
  await expect(page.locator(".cf")).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({path:info.outputPath("clube-funil-390.png"),fullPage:false});
});

test("Sem pedido no período o bloco não inventa diagnóstico",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,EMPTY);
  await open(page,1440);
  await expect(page.getByRole("heading",{name:"Como seu clube funciona"})).toBeVisible();
  await expect(page.locator(".cf")).toHaveCount(0);
});

test("Resumo fora do ar não derruba a tela do clube",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,null,{down:true});
  await open(page,1440);
  await expect(page.getByRole("heading",{name:"Como seu clube funciona"})).toBeVisible();
  await expect(page.locator(".cf")).toHaveCount(0);
});
