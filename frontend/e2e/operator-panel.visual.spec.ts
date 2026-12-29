import {expect,test,type Page} from "@playwright/test";

/* Painel da equipe da plataforma: fila de pendências, não relatório.
   O que importa aqui é que a loja com problema venha primeiro, que a liberação
   do comercial exija confirmação, e que quem não é operador veja uma porta
   fechada em vez de uma tela quebrada. */

type Row=ReturnType<typeof base> & {attention:{level:string;code:string;text:string}[]};

function base(){
  return {
    slug:"loja-online",name:"Bibelô",platform:"nuvemshop",status:"active",
    status_label:"Ativa",created_at:"2026-01-10T12:00:00Z",
    club:{configured:true,active:true,mode:"test",commercial:false,counter_enabled:true,
          online_earning:true,blockers:[],commercial_readiness:[]},
    subscription:{plan:{code:"pro",name:"Pro",price_cents:14900,max_participants:null},
                  provider:"manual",state:"active",state_label:"Em dia",
                  trial_ends_at:null,period_end:null,grants_allowed:true,blockers:[]},
    plan_limit:null,signup:{blockers:[]},
    participants:{active:16,total:18},reviews:{pending:0,oldest_at:null},
    sales:{total:42,last_at:new Date().toISOString()},
    integration:{connected:true,connected_at:"2026-01-10T12:00:00Z",store_id:"555",
                 events:9,last_event_at:new Date().toISOString(),stuck_rechecks:0},
    attention:[] as {level:string;code:string;text:string}[],
  };
}

function store(over:Partial<Row>={}):Row{
  return {...base(),...over};
}

const PLANS={plans:[{code:"pro",name:"Pro",price_cents:14900,max_participants:null,
                     active:true,published:false,needs_republish:false,
                     published_price_cents:null,live_subscriptions:1}],
             states:[{value:"active",label:"Em dia"},{value:"past_due",label:"Em atraso"}],
             providers:[{value:"manual",label:"Conferido à mão"}],
             mercadopago_configured:false};

async function panel(page:Page,stores:Row[],status=200){
  await page.context().addCookies([
    {name:"csrftoken",value:"csrf-de-teste",domain:"127.0.0.1",path:"/"},
  ]);
  // A retaguarda é outra consulta e carrega por fora: mockada para não deixar
  // a aba num estado de erro no meio de um teste que não é sobre ela.
  await page.route("**/api/v1/operator/backoffice/",r=>r.fulfill({
    status:200,contentType:"application/json",body:JSON.stringify({
      privacy:[],orphans:[],divergences:[],registrations:[],
      email:{window_hours:24,total:0,failed:0},
      totals:{privacy:0,orphans:0,divergences:0,registrations:0,high:0}})}));
  await page.route("**/api/v1/operator/plans/",r=>r.fulfill({
    status,contentType:"application/json",body:JSON.stringify(PLANS)}));
  await page.route("**/api/v1/operator/stores/",r=>r.fulfill({
    status,contentType:"application/json",
    body:JSON.stringify(status===200?{
      generated_at:new Date().toISOString(),stores,
      totals:{stores:stores.length,
              needs_attention:stores.filter(s=>s.attention.length).length,
              high:stores.filter(s=>s.attention.some(a=>a.level==="alto")).length,
              commercial:0,granting:stores.length,participants_active:16,reviews_pending:0},
    }:{detail:"Área restrita à equipe da plataforma."})}));
}

for(const width of [390,1440]){
  test("A loja com pendência vem primeiro e diz o que fazer em "+width+"px",async({page},info)=>{
    await page.setViewportSize({width,height:900});
    await panel(page,[store({
      attention:[{level:"alto",code:"conferencia_parada",
                  text:"3 venda(s) esperando conferência há 4 dia(s)."}],
      reviews:{pending:3,oldest_at:"2026-12-20T12:00:00Z"},
    })]);
    await page.goto("/operador");
    await expect(page.getByRole("heading",{name:"Operação"})).toBeVisible();
    await expect(page.getByText("esperando conferência há 4 dia(s)")).toBeVisible();
    await expect(page.getByText("Precisa de ação").first()).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath("operador-"+width+".png"),fullPage:true});
  });
}

test("Liberar o comercial exige confirmação e mostra o que falta",async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await panel(page,[store({
    club:{configured:true,active:true,mode:"test",commercial:false,counter_enabled:true,
          online_earning:true,blockers:[],
          commercial_readiness:["Regulamento e aviso de privacidade publicados"]},
  })]);
  let sent:unknown=null;
  await page.route("**/api/v1/operator/stores/loja-online/operation/",r=>{
    sent=r.request().postDataJSON();
    return r.fulfill({status:200,contentType:"application/json",
      body:JSON.stringify({store_slug:"loja-online",mode:"commercial",previous:"test"})});});
  await page.goto("/operador");
  // exact: o botão do estado vazio ("Ver todas as lojas") contém este mesmo texto.
  await page.getByRole("button",{name:"Todas as lojas",exact:true}).click();
  await page.getByRole("button",{name:"Liberar modo comercial"}).click();
  // Um clique não libera: aparece o aviso dos tetos e o que ainda falta.
  expect(sent).toBeNull();
  await expect(page.getByText("Regulamento e aviso de privacidade publicados")).toBeVisible();
  await expect(page.getByText(/R\$ 2\.000 para R\$ 10\.000/)).toBeVisible();
  await page.getByRole("button",{name:"Confirmar comercial"}).click();
  await expect.poll(()=>sent).toEqual({mode:"commercial",confirm:"COMMERCIAL"});
});

test("Quem não é operador vê uma porta fechada, não uma tela quebrada",async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await panel(page,[],403);
  await page.goto("/operador");
  await expect(page.getByRole("heading",{name:"Área da equipe Vidalys"})).toBeVisible();
  await expect(page.getByRole("link",{name:"Ir para o painel da loja"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Liberar modo comercial"})).toHaveCount(0);
});

test("Sem pendência, o painel diz isso em vez de ficar vazio",async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await panel(page,[store()]);
  await page.goto("/operador");
  await expect(page.getByRole("heading",{name:"Nenhuma loja com pendência"})).toBeVisible();
  await page.getByRole("button",{name:"Ver todas as lojas",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Bibelô"})).toBeVisible();
  await expect(page.getByText("Nada pendente nesta loja.")).toBeVisible();
});
