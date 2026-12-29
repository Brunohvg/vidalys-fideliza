import {useEffect,useMemo,useState} from "react";
import {Check,ClipboardCopy,Store,TriangleAlert} from "lucide-react";
import {ApiError,merchantApi,type StorefrontPromo} from "./api";
import "./vf-ui.css";
import "./storefront-invite.css";

/* Meu clube → Vitrine. O lojista decide o que aparece na loja dele.

   Nasce desligado. A prévia é montada com os mesmos textos e a mesma cor que
   vão para a vitrine, para ele ver antes de ligar em vez de descobrir depois.

   O card NUNCA cobre a tela no celular: vira folha no rodapé. A tela diz isso
   em voz alta, porque é a diferença entre um convite e uma penalidade de
   buscador no site inteiro da loja. */

const LAYOUTS:[StorefrontPromo["layout"],string,string][]=[
  ["bar","Barra discreta","Fica no rodapé, sem tapar nada."],
  ["card","Card em destaque","Chama mais atenção. No celular vira folha no rodapé."],
];
const TRIGGERS:[StorefrontPromo["trigger"],string][]=[
  ["load","Assim que a página abre"],
  ["delay","Depois de alguns segundos"],
  ["cart","Só no carrinho"],
];
const FREQ:[number,string][]=[[0,"Sempre"],[1,"1 dia"],[7,"7 dias"],[30,"30 dias"]];
const HEX=/^#[0-9a-fA-F]{6}$/;

export default function StorefrontInvite({tenantId,canEdit}:{tenantId:string;canEdit:boolean}){
  const [promo,setPromo]=useState<StorefrontPromo|null>(null);
  const [storeId,setStoreId]=useState<string|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [saved,setSaved]=useState(false);
  const [copied,setCopied]=useState(false);

  useEffect(()=>{
    let alive=true;
    merchantApi.storefrontPromo(tenantId)
      .then(r=>{if(alive){setPromo(r.promo);setStoreId(r.store_id);}})
      .catch(cause=>{if(alive)setError(cause instanceof ApiError?cause.message:"Não foi possível carregar.");});
    return()=>{alive=false};
  },[tenantId]);

  const set=<K extends keyof StorefrontPromo>(key:K,value:StorefrontPromo[K])=>{
    setPromo(p=>p?{...p,[key]:value}:p);setSaved(false);
  };

  const save=async()=>{
    if(!promo)return;
    if(!HEX.test(promo.accent)){setError("A cor precisa ser hexadecimal, como #6A3DF0.");return;}
    setBusy(true);setError("");
    try{
      const r=await merchantApi.saveStorefrontPromo(tenantId,promo);
      setPromo(r.promo);setSaved(true);
    }catch(cause){
      setError(cause instanceof ApiError?cause.message:"Não foi possível salvar agora.");
    }finally{setBusy(false);}
  };

  const snippet=useMemo(()=>{
    const api=window.location.origin;
    return `<div id="vf-clube" data-api="${api}" data-store="${storeId??"SEU_ID_DA_LOJA"}"></div>\n<script src="${api}/static/clube-vitrine.js" defer></script>`;
  },[storeId]);

  const copy=async()=>{
    try{await navigator.clipboard.writeText(snippet);setCopied(true);window.setTimeout(()=>setCopied(false),2500);}
    catch{setError("Não foi possível copiar. Selecione o código e copie à mão.");}
  };

  if(!promo) return <section className="vf-screen si"><p className="vf-muted">{error||"Carregando…"}</p></section>;

  const accentOk=HEX.test(promo.accent);
  const head=promo.headline||"Clube da loja";
  const body=promo.body||"Ganhe de volta em cada compra. É grátis para participar.";
  const cta=promo.cta||"Quero participar";

  return (
    <section className="vf-screen si" aria-labelledby="si-title">
      <div className="vf-head">
        <div>
          <span className="vf-eyebrow">Meu clube</span>
          <h1 id="si-title" className="vf-h1">Convite na vitrine</h1>
        </div>
        <span className={"vf-chip "+(promo.enabled?"is-ok":"is-soft")}>
          {promo.enabled?"Ligado":"Desligado"}
        </span>
      </div>

      {error && <p className="si-error" role="alert">{error}</p>}
      {saved && <p className="si-done" role="status"><Check size={16} aria-hidden="true"/> Salvo. A vitrine pega em até um minuto.</p>}

      <div className="si-cols">
        <div className="vf-card si-form">
          <label className="si-switch">
            <input type="checkbox" checked={promo.enabled} disabled={!canEdit}
                   onChange={e=>set("enabled",e.target.checked)}/>
            <span><strong>Mostrar o convite na minha loja</strong>
              <span className="vf-muted vf-small">Nada aparece na vitrine enquanto isto estiver desligado.</span></span>
          </label>

          <fieldset className="si-field">
            <legend>Formato</legend>
            {LAYOUTS.map(([value,label,hint])=>(
              <label key={value} className={"si-opt"+(promo.layout===value?" is-on":"")}>
                <input type="radio" name="si-layout" checked={promo.layout===value} disabled={!canEdit}
                       onChange={()=>set("layout",value)}/>
                <span><strong>{label}</strong><span className="vf-muted vf-small">{hint}</span></span>
              </label>
            ))}
          </fieldset>

          <label className="si-row"><span>Quando aparece</span>
            <select value={promo.trigger} disabled={!canEdit}
                    onChange={e=>set("trigger",e.target.value as StorefrontPromo["trigger"])}>
              {TRIGGERS.map(([v,l])=><option key={v} value={v}>{l}</option>)}
            </select>
          </label>

          {promo.trigger==="delay" && (
            <label className="si-row"><span>Depois de quantos segundos</span>
              <input type="number" min={1} max={60} value={promo.delay_seconds} disabled={!canEdit}
                     onChange={e=>set("delay_seconds",Math.max(1,Math.min(60,Number(e.target.value)||1)))}/>
            </label>
          )}

          <label className="si-row"><span>Se a pessoa fechar, esperar</span>
            <select value={promo.frequency_days} disabled={!canEdit}
                    onChange={e=>set("frequency_days",Number(e.target.value))}>
              {FREQ.map(([v,l])=><option key={v} value={v}>{l}</option>)}
            </select>
          </label>

          <label className="si-row si-col"><span>Título <em>(opcional)</em></span>
            <input type="text" maxLength={90} value={promo.headline} disabled={!canEdit}
                   placeholder="Clube da loja" onChange={e=>set("headline",e.target.value)}/>
          </label>
          <label className="si-row si-col"><span>Texto <em>(opcional)</em></span>
            <input type="text" maxLength={160} value={promo.body} disabled={!canEdit}
                   placeholder="Deixe vazio e o sistema escreve com a sua regra real"
                   onChange={e=>set("body",e.target.value)}/>
          </label>
          <label className="si-row si-col"><span>Botão <em>(opcional)</em></span>
            <input type="text" maxLength={30} value={promo.cta} disabled={!canEdit}
                   placeholder="Quero participar" onChange={e=>set("cta",e.target.value)}/>
          </label>

          <label className="si-row"><span>Cor</span>
            <span className="si-color">
              <input type="color" value={accentOk?promo.accent:"#6A3DF0"} disabled={!canEdit}
                     aria-label="Cor do convite" onChange={e=>set("accent",e.target.value.toUpperCase())}/>
              <input type="text" maxLength={7} value={promo.accent} disabled={!canEdit}
                     onChange={e=>set("accent",e.target.value.toUpperCase())}/>
            </span>
          </label>

          <label className="si-switch">
            <input type="checkbox" checked={promo.show_cart_value} disabled={!canEdit}
                   onChange={e=>set("show_cart_value",e.target.checked)}/>
            <span><strong>No carrinho, mostrar quanto aquela compra rende</strong>
              <span className="vf-muted vf-small">O número sai da mesma conta que credita de verdade.</span></span>
          </label>

          {canEdit && <button type="button" className="vf-btn is-primary" disabled={busy} onClick={()=>void save()}>
            {busy?"Salvando…":"Salvar convite"}
          </button>}
          {!canEdit && <p className="vf-muted vf-small">Só o dono ou um administrador muda a vitrine.</p>}
        </div>

        <div className="si-side">
          <div className="vf-card si-preview" aria-label="Prévia do convite">
            <span className="vf-eyebrow">Prévia</span>
            <div className={"si-demo is-"+promo.layout} style={{["--si-accent" as string]:accentOk?promo.accent:"#6A3DF0"}}>
              <div>
                <strong>{head}</strong>
                <p>{body}</p>
                {promo.show_cart_value && <p className="si-demo-val">Esta compra te daria R$ 12,30 de volta</p>}
              </div>
              <span className="si-demo-cta">{cta}</span>
            </div>
            <p className="vf-muted vf-small">
              <TriangleAlert size={13} aria-hidden="true"/> No celular, o card vira folha no rodapé e
              nunca cobre a tela — interstitial que tapa a tela é penalizado pelo Google no site inteiro.
            </p>
          </div>

          <div className="vf-card si-code">
            <span className="vf-eyebrow"><Store size={13} aria-hidden="true"/> Cole uma vez no seu tema</span>
            <p className="vf-muted vf-small">
              Loja → Layout → Editar HTML, logo antes de <code>&lt;/body&gt;</code>. Depois disso tudo
              se muda aqui, sem voltar no tema.
            </p>
            <pre><code>{snippet}</code></pre>
            <button type="button" className="vf-btn is-small" onClick={()=>void copy()}>
              <ClipboardCopy size={15} aria-hidden="true"/> {copied?"Copiado":"Copiar código"}
            </button>
            {!storeId && <p className="vf-muted vf-small">
              Conecte a loja na Nuvemshop para o código vir com o id preenchido.
            </p>}
          </div>
        </div>
      </div>
    </section>
  );
}
