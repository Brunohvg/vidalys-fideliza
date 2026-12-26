import {expect,test,type Page} from "@playwright/test";

/* Fim da instalação pela loja de aplicativos da Nuvemshop: a loja chega sem dono
   e o vínculo nasce de quem está autenticado, não do código da Nuvemshop. */

const TOKEN="kY3b-instalacao-de-teste-0123456789";

async function session(page:Page,authenticated:boolean){
  // Sem o cookie de CSRF a camada de API nem chega a enviar o POST.
  await page.context().addCookies([
    {name:"csrftoken",value:"csrf-de-teste",domain:"127.0.0.1",path:"/"},
  ]);
  await page.route("**/api/v1/auth/session/",r=>r.fulfill({
    contentType:"application/json",
    body:JSON.stringify(authenticated
      ?{authenticated:true,user:{username:"lojista@example.invalid",display_name:"Loja nova"},tenants:[]}
      :{authenticated:false}),
  }));
}

for(const width of [390,1440]){
  test("Loja conectada pede para assumir, e o token sai da URL em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:900});
    await session(page,true);
    let sent:unknown=null;
    await page.route("**/api/v1/nuvemshop/install/claim/",r=>{sent=r.request().postDataJSON();
      return r.fulfill({status:201,contentType:"application/json",
        body:JSON.stringify({tenant_id:"t1",store_slug:"loja-777",store_name:"Bibelô",store_id:"777"})});});
    await page.goto("/instalar?reivindicacao="+encodeURIComponent(TOKEN));
    await expect(page.getByRole("heading",{name:"Terminar a instalação"})).toBeVisible();
    await expect(page.getByText("Loja nova")).toBeVisible();
    await expect(page).toHaveURL(/\/instalar$/);                       // token fora do histórico
    expect(page.url()).not.toContain(TOKEN);
    await page.getByLabel("Nome da loja").fill("Bibelô");
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("instalar-"+width+".png"),fullPage:true});
    await page.getByRole("button",{name:"Assumir esta loja"}).click();
    await expect.poll(()=>sent).toEqual({token:TOKEN,store_name:"Bibelô"});
  });
}

test("Sem sessão, a página pede para entrar antes de assumir",async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await session(page,false);
  let claimed=false;
  await page.route("**/api/v1/nuvemshop/install/claim/",r=>{claimed=true;return r.fulfill({status:201,body:"{}"});});
  await page.goto("/instalar?reivindicacao="+encodeURIComponent(TOKEN));
  await expect(page.getByText("Sua loja foi conectada")).toBeVisible();
  await expect(page.getByRole("button",{name:"Assumir esta loja"})).toHaveCount(0);
  expect(claimed).toBe(false);
});

test("Loja que já tem responsável não oferece assumir",async({page})=>{
  await session(page,true);
  await page.goto("/instalar?resultado=known");
  await expect(page.getByRole("heading",{name:"Esta loja já tem responsável"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Assumir esta loja"})).toHaveCount(0);
  await expect(page.getByRole("link",{name:"Ir para o painel"})).toBeVisible();
});

test("Recusa da Nuvemshop explica sem culpar a cliente",async({page})=>{
  await session(page,true);
  await page.goto("/instalar?resultado=scopes");
  await expect(page.getByRole("heading",{name:"Permissões além do combinado"})).toBeVisible();
});
