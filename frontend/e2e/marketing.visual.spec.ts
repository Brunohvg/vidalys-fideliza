import {expect,test} from "@playwright/test";

for(const width of [390,768,1440]){
  test("Apresentação comercial é clara e sem overflow em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:900});
    await page.goto("/");
    await expect(page.getByRole("heading",{level:1,name:/Seus clientes sempre voltam!/})).toBeVisible();
    await expect(page.locator(".loyalty-home-sample")).toContainText("EXEMPLO ILUSTRATIVO");
    await expect(page.locator(".loyalty-home-gift")).toHaveAttribute("src","/loyalty-gift.svg");
    await expect(page.getByRole("link",{name:"Conhecer o Fideliza"})).toHaveAttribute("href","/cadastrar");
    await expect(page.getByRole("navigation",{name:"Apresentação comercial"})).toBeVisible();
    const overflowDetails=await page.evaluate(()=>({overflow:document.documentElement.scrollWidth-innerWidth,offenders:[...document.querySelectorAll("body *")].filter(el=>{const r=el.getBoundingClientRect();return r.right>innerWidth+1||r.left< -1}).slice(0,12).map(el=>({tag:el.tagName,cls:String(el.className).slice(0,120),left:Math.round(el.getBoundingClientRect().left),right:Math.round(el.getBoundingClientRect().right)}))}));
    expect(overflowDetails.overflow,JSON.stringify(overflowDetails)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("marketing-home-"+width+".png"),fullPage:true});
    await expect(page.getByRole("link",{name:"Entrar",exact:true}).first()).toHaveAttribute("href","/entrar");
    await page.getByRole("navigation",{name:"Apresentação comercial"}).getByRole("link",{name:"Segmentos"}).click();
    await expect(page).toHaveURL(/\/conhecer\/segmentos$/);
    await expect(page.getByRole("heading",{name:"Artesanato e aviamentos"})).toBeVisible();
    const overflowInfo=await page.evaluate(()=>({overflow:document.documentElement.scrollWidth-innerWidth,offenders:[...document.querySelectorAll(".vf-market *")].map(el=>({el,r:el.getBoundingClientRect()})).filter(({r})=>r.right>innerWidth+1||r.left< -1).slice(0,12).map(({el,r})=>({tag:el.tagName,cls:typeof el.className==="string"?el.className:"",left:Math.round(r.left),right:Math.round(r.right)}))}));
    expect(overflowInfo.overflow,JSON.stringify(overflowInfo)).toBeLessThanOrEqual(1);
  });
}
test("Catálogo de integrações permite buscar e não anuncia conexão fictícia",async({page},info)=>{
  await page.setViewportSize({width:390,height:860});
  await page.goto("/conhecer/integracoes");
  await expect(page.getByRole("heading",{name:"Nuvemshop"})).toBeVisible();
  // A vitrine fala com lojista: nenhum rótulo de estado interno de
  // engenharia. "Em liberação" diz o mesmo sem ensinar nosso jargão.
  await expect(page.getByText("Em liberação",{exact:true}).first()).toBeVisible();
  await expect(page.getByText("homologação")).toHaveCount(0);
  await expect(page.getByRole("heading",{name:"Vidalys Flow"})).toBeVisible();
  await page.getByRole("searchbox",{name:"Buscar integração"}).fill("Nuvemshop");
  await expect(page.getByRole("heading",{name:"Nuvemshop"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Vidalys Flow"})).toHaveCount(0);
  await page.getByRole("searchbox",{name:"Buscar integração"}).fill("XYZ-inexistente");
  await expect(page.getByRole("status")).toContainText("Nenhuma integração encontrada");
  await page.screenshot({path:info.outputPath("marketing-integrations-390.png"),fullPage:true});
});
test("Recursos explicam o que já funciona e o que ainda está planejado",async({page})=>{
  await page.goto("/conhecer/recursos");
  await expect(page.getByRole("heading",{name:"Clube com a marca da sua loja"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Pontos e descontos resgatáveis"})).toBeVisible();
  // "Planejado" era rótulo nosso; o lojista lê "Em breve". O teste segue
  // exigindo que o que não existe apareça marcado como não existe.
  await expect(page.getByText("Em breve",{exact:true}).first()).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
});
