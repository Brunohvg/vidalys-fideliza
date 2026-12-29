import {expect,test,type Page} from "@playwright/test";

/* Configurações → Equipe. Antes era um placeholder com "Convites em breve" e
   só a pessoa logada. O que importa agora: listar de verdade, dizer que não
   sai convite por e-mail, e não deixar ninguém mexer no próprio acesso. */

const tenant={id:"8b2d4f6a-7777-4b3c-8d4e-5f6a7b8c9d0e",name:"Loja Equipe",slug:"loja-equipe",
  status:"active",role:"owner",platform:"independent"};
const json=(b:unknown)=>({status:200,contentType:"application/json",body:JSON.stringify(b)});

const TEAM={
  members:[
    {id:"m1",user_id:"u1",name:"Bruno",email:"bruno@loja.com.br",role:"owner",
     role_label:"Proprietário",since:"2026-01-02T12:00:00Z"},
    {id:"m2",user_id:"u2",name:"Carla",email:"carla@loja.com.br",role:"analyst",
     role_label:"Analista",since:"2026-05-02T12:00:00Z"},
  ],
  my_membership_id:"m1",my_role:"owner",can_manage:true,invites_by_email:false};

async function merchant(page:Page,team:unknown,onPost?:(d:unknown)=>void){
  await page.context().addCookies([{name:"csrftoken",value:"t",domain:"127.0.0.1",path:"/"}]);
  await page.route("**/api/v1/auth/session/",r=>r.fulfill(json(
    {authenticated:true,user:{username:"bruno@loja.com.br",display_name:"Bruno"},tenants:[tenant]})));
  // Configurações só monta a navegação depois que estes três respondem.
  await page.route("**/api/v1/tenants/**/settings/",r=>r.fulfill(json({
    tenant_id:tenant.id,tenant_name:tenant.name,tenant_slug:tenant.slug,tenant_status:"active",
    can_edit:true,version:0,public_link:null,
    branding:{program_name:"Clube Equipe",primary_color:"#6A3DF0",accent_color:"#FFC857",
      support_email:"contato@loja.com.br"},
    features:{public_signup_enabled:true,signup_blockers:[],
      email_delivery_enabled:true,customer_preview_enabled:false,
      cashback_activation_enabled:false,custom_domain_available:false},
    note:"QA"})));
  await page.route("**/api/v1/tenants/**/nuvemshop/status/",r=>r.fulfill(json(
    {configured:false,connected:false})));
  await page.route("**/api/v1/tenants/**/privacy/requests/",r=>r.fulfill(json(
    {pending_total:0,access_requests:0,deletion_requests:0,items:[],note:""})));
  await page.route("**/api/v1/tenants/**/team/",r=>{
    if(r.request().method()==="POST"){onPost?.(r.request().postDataJSON());
      return r.fulfill({status:201,contentType:"application/json",
        body:JSON.stringify({member:TEAM.members[1]})});}
    return r.fulfill(json(team));});
}

const open=async(page:Page,width:number)=>{
  await page.goto("/app/visao-geral");
  if(width<=1020)await page.getByRole("button",{name:"Abrir menu"}).click();
  await page.locator(".portal-nav").getByRole("button",{name:"Configurações",exact:true}).click();
  await page.getByRole("navigation",{name:"Seções das configurações"})
    .getByRole("button",{name:/Equipe e acessos/}).click();
};

for(const width of [390,1440]){
  test("A equipe real aparece em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:width===390?844:900});
    await merchant(page,TEAM);
    await open(page,width);
    await expect(page.getByText("bruno@loja.com.br")).toBeVisible();
    await expect(page.getByText("carla@loja.com.br")).toBeVisible();
    await expect(page.getByText("2 pessoa(s)")).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("equipe-"+width+".png"),fullPage:true});
  });
}

test("A tela avisa que daqui não sai convite por e-mail",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,TEAM);
  await open(page,1440);
  await expect(page.getByText("já ter uma conta",{exact:false})).toBeVisible();
});

test("Ninguém mexe no próprio acesso: a sua linha não tem botão",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,TEAM);
  await open(page,1440);
  const mine=page.locator(".tb-item").filter({hasText:"bruno@loja.com.br"});
  await expect(mine.getByText("você")).toBeVisible();
  await expect(mine.getByRole("button",{name:/Tirar acesso/})).toHaveCount(0);
  const other=page.locator(".tb-item").filter({hasText:"carla@loja.com.br"});
  await expect(other.getByRole("button",{name:/Tirar acesso/})).toBeVisible();
});

test("Tirar acesso pede confirmação e diz o que acontece",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,TEAM);
  await open(page,1440);
  await page.locator(".tb-item").filter({hasText:"carla@loja.com.br"})
    .getByRole("button",{name:/Tirar acesso/}).click();
  await expect(page.getByText("A conta dela continua existindo",{exact:false})).toBeVisible();
});

test("Analista vê a equipe mas não mexe",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await merchant(page,{...TEAM,my_membership_id:"m2",my_role:"analyst",can_manage:false});
  await open(page,1440);
  await expect(page.getByText("carla@loja.com.br")).toBeVisible();
  await expect(page.getByRole("button",{name:/Dar acesso/})).toHaveCount(0);
  await expect(page.getByRole("button",{name:/Tirar acesso/})).toHaveCount(0);
});

test("Dar acesso manda e-mail e papel",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  let sent:unknown=null;
  await merchant(page,TEAM,d=>{sent=d;});
  await open(page,1440);
  await page.getByPlaceholder("email@daloja.com.br").fill("novo@loja.com.br");
  await page.getByRole("button",{name:/Dar acesso/}).click();
  await expect.poll(()=>sent).toEqual({email:"novo@loja.com.br",role:"analyst"});
});
