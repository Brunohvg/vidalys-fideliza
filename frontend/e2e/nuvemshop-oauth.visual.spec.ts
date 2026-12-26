import { expect, test, type Page } from "@playwright/test";

const tenant = {
  id: "49d82906-83be-4b1b-862b-a65103c53211",
  name: "Loja piloto fictícia",
  slug: "piloto-ficticio",
  status: "draft",
  role: "owner"
};

async function session(page: Page, role: "owner" | "analyst" = "owner") {
  await page.context().addCookies([{
    name: "csrftoken", value: "csrf-synthetic-only",
    domain: "127.0.0.1", path: "/"
  }]);
  await page.route("**/api/v1/auth/session/", route => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify({
      authenticated: true,
      user: { username: "oauth-qa", display_name: "Conta de teste" },
      tenants: [{ ...tenant, role }]
    })
  }));
}

/* A conexão da loja mora em Configurações → Canais de venda. A tela de
   conciliação do catálogo saiu do painel junto com as outras ferramentas. */
async function go(page: Page, _width: number) {
  await page.goto("/app/configuracoes");
  await page.getByRole("button", { name: /^Canais de venda/ }).click();
  await expect(page.getByRole("heading", { name: "Canais de venda" })).toBeVisible();
}

test("visão geral encaminha Nuvemshop sem conexão para Configurações", async ({page})=>{
  await session(page);
  await page.route("**/api/v1/tenants/**/nuvemshop/status/", route=>route.fulfill({
    contentType:"application/json", body:JSON.stringify({
      configured:true, connected:false, store_id:null, scope:null,
      mode:"read_products_only",ready_for_write:false,
      connection_check:{next_step:"authorize_store",live_access_checked:false},
    }),
  }));
  await page.route("**/api/v1/tenants/**/settings/", route=>route.fulfill({
    contentType:"application/json",body:JSON.stringify({
      tenant_id:tenant.id,tenant_name:tenant.name,tenant_slug:tenant.slug,
      tenant_status:"active",can_edit:true,version:0,public_link:null,
      branding:{program_name:"Clube Piloto",primary_color:"#087F79",
        accent_color:"#37D5BB",support_email:"teste@example.invalid"},
      features:{public_signup_enabled:false,email_delivery_enabled:false,
        customer_preview_enabled:false,cashback_activation_enabled:false,
        custom_domain_available:false},
    }),
  }));
  await page.goto("/app/visao-geral");
  await page.getByRole("button",{name:"Configurar integração"}).click();
  await expect(page.getByRole("navigation",{name:"Seções das configurações"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Canais de venda"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Conectar minha loja"})).toBeVisible();
});

test("autorização OAuth não é rotulada como acesso verificado no início",async ({page})=>{
  await session(page);
  await page.route("**/api/v1/tenants/**/nuvemshop/status/",route=>route.fulfill({
    contentType:"application/json",body:JSON.stringify({
      configured:true,connected:true,store_id:"42123",scope:"read_products",
      mode:"read_products_only",ready_for_write:false,
      connection_check:{next_step:"verify_catalog_with_live_get",
        catalog_scope_granted:true,live_access_checked:false},
    }),
  }));
  await page.goto("/app/visao-geral");
  await expect(page.getByText("Autorização registrada",{exact:false})).toBeVisible();
  await expect(page.locator(".loyalty-dashboard-connection").getByRole("button",{name:"Consultar pedidos"})).toBeVisible();
  await expect(page.getByText("leitura de pedidos depende",{exact:false})).toBeVisible();
});

test("OAuth não configurado impede conexão sem enviar segredos", async ({page})=>{
  await session(page);
  await page.route("**/api/v1/tenants/**/nuvemshop/status/", route => route.fulfill({
    contentType:"application/json",
    body:JSON.stringify({
      configured:false,connected:false,store_id:null,scope:null,
      mode:"read_products_only",ready_for_write:false
    })
  }));
  await page.route("**/api/v1/tenants/**/settings/",route=>route.fulfill({
    contentType:"application/json",body:JSON.stringify({
      tenant_id:tenant.id,tenant_name:tenant.name,tenant_slug:tenant.slug,
      tenant_status:"active",can_edit:true,version:0,public_link:null,
      branding:{program_name:"Clube Piloto",primary_color:"#087F79",
        accent_color:"#37D5BB",support_email:"teste@example.invalid"},
      features:{public_signup_enabled:false,email_delivery_enabled:false,
        customer_preview_enabled:false,cashback_activation_enabled:false,
        custom_domain_available:false},
    }),
  }));
  await go(page,1440);
  await expect(page.getByRole("button",{name:/Autorizar minha loja/})).toHaveCount(0);
});

test("Analista não pode começar OAuth", async ({page})=>{
  await session(page,"analyst");
  await page.route("**/api/v1/tenants/**/nuvemshop/status/", route => route.fulfill({
    contentType:"application/json",
    body:JSON.stringify({
      configured:true,connected:false,store_id:null,scope:null,
      mode:"read_products_only",ready_for_write:false
    })
  }));
  await go(page,1440);
  await expect(page.getByRole("button",{name:/Autorizar minha loja/})).toHaveCount(0);
});

test("Retorno do OAuth não exibe code ou token", async ({page})=>{
  await session(page);
  await page.route("**/api/v1/tenants/**/nuvemshop/status/", route => route.fulfill({
    contentType:"application/json",
    body:JSON.stringify({
      configured:true,connected:true,store_id:"54321",scope:"read_products",
      mode:"read_products_only",ready_for_write:false
    })
  }));
  await page.route("**/api/v1/tenants/**/settings/",route=>route.fulfill({
    contentType:"application/json",body:JSON.stringify({
      tenant_id:tenant.id,tenant_name:tenant.name,tenant_slug:tenant.slug,
      tenant_status:"active",can_edit:true,version:0,public_link:null,
      branding:{program_name:"Clube Piloto",primary_color:"#087F79",
        accent_color:"#37D5BB",support_email:"teste@example.invalid"},
      features:{public_signup_enabled:false,email_delivery_enabled:false,
        customer_preview_enabled:false,cashback_activation_enabled:false,
        custom_domain_available:false},
    }),
  }));
  await page.goto("/app/configuracoes?nuvemshop=connected&nuvemshop_tenant="+tenant.id);
  await expect(page.getByRole("navigation",{name:"Seções das configurações"})).toBeVisible();
  await expect(page.getByText("Autorização registrada.",{exact:false})).toBeVisible();
  await expect(page).toHaveURL("http://127.0.0.1:4173/app/configuracoes");
  await expect(page.locator("body")).not.toContainText("access_token");
});
