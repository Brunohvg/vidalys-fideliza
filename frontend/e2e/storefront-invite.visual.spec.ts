import {expect,test,type Page} from "@playwright/test";

/* Meu clube → Vitrine. O que importa: nasce desligado, a prévia mostra o que
   vai para a loja, e a tela avisa do custo do card no celular. */

const tenant={id:"3c7a9e1b-6666-4b3c-8d4e-5f6a7b8c9d0e",name:"Loja Vitrine",slug:"loja-vitrine",
  status:"active",role:"owner",platform:"nuvemshop"};
const json=(b:unknown)=>({status:200,contentType:"application/json",body:JSON.stringify(b)});
const OFF={enabled:false,layout:"bar",trigger:"load",delay_seconds:5,headline:"",body:"",
  cta:"",accent:"#6A3DF0",frequency_days:7,show_cart_value:true};

async function merchant(page:Page,promo:Record<string,unknown>,onSave?:(d:unknown)=>void){
  await page.context().addCookies([{name:"csrftoken",value:"t",domain:"127.0.0.1",path:"/"}]);
  await page.route("**/api/v1/auth/session/",r=>r.fulfill(json(
    {authenticated:true,user:{username:"qa",display_name:"QA"},tenants:[tenant]})));
  await page.route("**/api/v1/tenants/**/storefront/promo/",r=>{
    if(r.request().method()==="PUT"){onSave?.(r.request().postDataJSON());
      return r.fulfill(json({promo:{...promo,...r.request().postDataJSON()}}));}
    return r.fulfill(json({promo,store_id:"2686287"}));});
}

const open=async(page:Page,width:number)=>{
  await page.goto("/app/visao-geral");
  if(width<=1020)await page.getByRole("button",{name:"Abrir menu"}).click();
  await page.locator("#portal-sidebar").getByRole("button",{name:/^Meu clube/}).click();
  await page.getByRole("tab",{name:"Vitrine"}).click();
};

for(const width of [390,1440]){
  test("A vitrine nasce desligada e mostra a prévia em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:width===390?844:900});
    await merchant(page,OFF);
    await open(page,width);
    await expect(page.getByRole("heading",{name:"Convite na vitrine"})).toBeVisible();
    // O chip, não a frase "...estiver desligado" logo abaixo.
    await expect(page.locator(".vf-head .vf-chip")).toHaveText("Desligado");
    await expect(page.getByText("Nada aparece na vitrine enquanto isto estiver desligado.")).toBeVisible();
    await expect(page.locator(".si-demo")).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("vitrine-"+width+".png"),fullPage:true});
  });
}

test("O aviso do celular está na tela, não só no código",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,OFF);
  await open(page,1440);
  await expect(page.getByText("nunca cobre a tela",{exact:false})).toBeVisible();
});

test("O código para colar já vem com o id da loja",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,OFF);
  await open(page,1440);
  // pre code: existe um <code> solto no texto de ajuda que também casaria.
  await expect(page.locator(".si-code pre code")).toContainText('data-store="2686287"');
  await expect(page.locator(".si-code pre code")).toContainText("clube-vitrine.js");
});

test("Ligar e salvar manda o que a tela mostra",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  let sent:Record<string,unknown>|null=null;
  await merchant(page,OFF,d=>{sent=d as Record<string,unknown>;});
  await open(page,1440);
  await page.getByLabel("Mostrar o convite na minha loja").check();
  await page.getByRole("button",{name:"Salvar convite"}).click();
  await expect.poll(()=>sent?.enabled).toBe(true);
  await expect(page.getByText("A vitrine pega em até um minuto")).toBeVisible();
});

test("Card escolhido muda a prévia",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,OFF);
  await open(page,1440);
  await expect(page.locator(".si-demo.is-bar")).toBeVisible();
  await page.getByRole("radio",{name:/Card em destaque/}).check();
  await expect(page.locator(".si-demo.is-card")).toBeVisible();
});
