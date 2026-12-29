import type { MarginInput, MarginResult } from "./finance";

export type PrivacyRequestsSummary = {
  pending_total: number;
  access_requests: number;
  deletion_requests: number;
  items: Array<{
    id: string;
    type: "data_access" | "deletion";
    received_at: string;
    status: "em_analise";
    protection_applied?: boolean;
    report_available: boolean;
    downloaded: boolean;
    can_confirm: boolean;
  }>;
  note: string;
};

export type TenantBranding = {
  program_name: string;
  primary_color: string;
  accent_color: string;
  support_email: string;
};
export type TenantPreferences = {
  tenant_id: string; tenant_name: string; tenant_slug: string;
  tenant_status: "draft"|"active"|"suspended";
  can_edit: boolean; version: number;
  branding: TenantBranding; public_link: null;
  features: {
    public_signup_enabled: boolean;
    /** Por que a adesão desta loja ainda não abriu. Vazio = aberta. */
    signup_blockers?: string[];
    subscription?: SubscriptionView;
    email_delivery_enabled: boolean;
    customer_preview_enabled: boolean;
    cashback_activation_enabled: false;
    loyalty_live_enabled: boolean;
    loyalty_live_editable_from_panel: false;
    custom_domain_available: false;
  };
  note: string;
};
export type TenantPreferencesSaved = {
  version: number; branding: TenantBranding; updated: boolean;
};

export type Store = {
  id: string;
  name: string;
  slug: string;
  platform: string;
  status: "draft" | "active" | "suspended";
  role: "owner" | "admin" | "analyst";
};

export type SessionInfo =
  | { authenticated: false; user: null; tenants: [] }
  | { authenticated: true; store_link_status?: "linked" | "missing";
      user: { username: string; display_name: string }; tenants: Store[] };

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
    this.name = "ApiError";
  }
}

function cookie(name: string): string | null {
  const pair = document.cookie.split("; ").find(value => value.startsWith(name + "="));
  return pair ? decodeURIComponent(pair.slice(name.length + 1)) : null;
}

const REQUEST_TIMEOUT_MS = 15_000;

function apiErrorMessage(body: unknown): string {
  if (body && typeof body === "object" && !Array.isArray(body)) {
    const record = body as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) return record.detail.slice(0, 350);
    // DRF serializer errors are often {field: ["message"]} without detail.
    const parts = Object.entries(record).slice(0, 3).map(([field, issue]) => {
      const messages = Array.isArray(issue) ? issue : [issue];
      const first = messages.find(v => typeof v === "string");
      return typeof first === "string" ? field + ": " + first : "";
    }).filter(Boolean);
    if (parts.length) return parts.join(" | ").slice(0, 350);
  }
  return "Não foi possível concluir a solicitação.";
}

async function requestWithTimeout(url: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  let expired = false;
  const timeout = setTimeout(() => {
    expired = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch {
    throw new ApiError(
      expired ? "A consulta demorou demais. Tente novamente." :
        "Não foi possível conectar ao servidor. Verifique a conexão.",
      expired ? 408 : 0,
    );
  } finally {
    clearTimeout(timeout);
  }
}

async function readResponse<T>(response: Response): Promise<T> {
  let body: unknown = null;
  try { body = await response.json(); } catch { /* no JSON body */ }
  if (!response.ok) {
    throw new ApiError(apiErrorMessage(body), response.status);
  }
  return body as T;
}

async function getJson<T>(url: string): Promise<T> {
  const response = await requestWithTimeout(url, {
    method: "GET", credentials: "same-origin", cache: "no-store",
  });
  return readResponse<T>(response);
}

async function writeJson<T>(method: "POST" | "PATCH" | "PUT", url: string, body: object): Promise<T> {
  const csrf = cookie("csrftoken");
  if (!csrf) throw new ApiError("Sessão de segurança não iniciada. Atualize a página.", 403);
  const response = await requestWithTimeout(url, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify(body)
  });
  return readResponse<T>(response);
}

async function deleteJson<T>(url: string): Promise<T> {
  const csrf = cookie("csrftoken");
  if (!csrf) throw new ApiError("Sessão de segurança não iniciada. Atualize a página.", 403);
  return readResponse<T>(await requestWithTimeout(url, {
    method: "DELETE", credentials: "same-origin", cache: "no-store",
    headers: { "X-CSRFToken": csrf }
  }));
}

async function postJson<T>(url: string, body: object): Promise<T> {
  return writeJson<T>("POST", url, body);
}

export type CampaignDraftInput = {
  title: string;
  goal: "second_purchase" | "reactivation" | "recurrence";
  cashback_rate_bps: number;
  ticket_cents: number;
  projected_paid_orders: number;
  budget_cents: number;
};

export type CampaignDraft = CampaignDraftInput & {
  id: string;
  version: number;
  status: "draft";
  created_at: string;
  updated_at: string;
  preview: {
    credit_per_order_cents: number;
    max_exposure_cents: number;
    exceeds_budget: boolean;
    assumptions_only: true;
  };
};

export type BenefitScenarioInput = {
  order_amount_cents: number;
  prior_paid_orders: number;
  days_since_last_paid_order?: number;
  committed_budget_cents?: number;
};

export type BenefitScenarioResult = {
  draft_id: string;
  draft_title: string;
  mode: "simulation_only";
  benefit_type: "cashback";
  goal: CampaignDraftInput["goal"];
  rule_version: number;
  state: "hypothetical_match" | "goal_not_met" | "budget_insufficient" | "reward_below_one_cent";
  goal_failure_code: string | null;
  hypothetical_goal_met: boolean;
  estimated_reward_cents: number;
  uncapped_reward_cents: number;
  remaining_budget_cents: number;
  forecast: CampaignDraft["preview"];
  activation_available: false;
  requires_verified_purchase_and_identity: true;
  requires_independent_payment_reconciliation: true;
  credit_eligible: false;
  ledger_writes_performed: 0;
};

export type CampaignDraftList = {
  mode: "draft_only";
  activation_available: false;
  items: CampaignDraft[];
};

export type CampaignPlanInput = MarginInput & {
  projected_paid_orders: number;
  campaign_budget_cents: number;
  already_committed_cents: number;
};

export type CampaignPlanResult = {
  mode: "planning_only";
  status: "cost_unknown" | "margin_already_below_target" |
    "budget_already_exceeded" | "cashback_exceeds_margin" |
    "campaign_budget_exceeded" | "within_limits";
  automatically_approved: false;
  projected_paid_orders: number;
  cashback_rate_bps: number;
  per_order_net_revenue_cents: number;
  per_order_cashback_cents: number;
  campaign_budget_cents: number;
  already_committed_cents: number;
  available_campaign_budget_cents: number;
  projected_new_exposure_cents: number;
  projected_total_exposure_cents: number;
  estimated_order_capacity: number | null;
  budget_within_limit: boolean;
  margin_within_target: boolean;
  maximum_margin_rate_bps: number | null;
  maximum_budget_rate_bps: number;
  suggested_limit_rate_bps: number | null;
  per_order_contribution_after_cents: number | null;
  projected_contribution_after_cents: number | null;
  warnings: string[];
};

export type CostReviewStatus = "missing_cost" | "needs_review" | "missing_price" | "ready_for_simulation";

export type CostItem = {
  id: string;
  reference: string;
  sku: string;
  external_variant_id: string;
  name: string;
  unit_cost_cents: number | null;
  selling_price_cents: number | null;
  provenance: string;
  verified_at: string | null;
  verified_by_name: string | null;
  version: number;
  review_status: CostReviewStatus;
  created_at: string;
  updated_at: string;
};

export type CostList = {
  summary: { total: number; missing_cost: number; needs_review: number; missing_price: number; ready: number };
  total_filtered: number;
  limit: number;
  offset: number;
  data_status: "manual_only";
  items: CostItem[];
};

export type CostItemInput = {
  reference?: string;
  name?: string;
  sku?: string;
  external_variant_id?: string;
  unit_cost_cents?: number | null;
  selling_price_cents?: number | null;
  provenance?: string;
  verify_cost?: boolean;
  expected_version?: number;
};

export type CostHistoryEntry = {
  action: "create" | "update";
  version: number;
  created_at: string;
  by: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown>;
};

export type DiscountRewardDraft = {
  id:string;title:string;points_cost:number;discount_cents:number;
  min_order_cents:number;max_redemptions:number;
  status:"draft"|"published";published:boolean;published_at?:string|null;
  redemption_enabled:false;
};
export type DiscountRewardDraftInput = Omit<DiscountRewardDraft,
  "id"|"status"|"published"|"published_at"|"redemption_enabled">;
export type CampaignGoal = "second_purchase"|"reactivation"|"recurrence"|"near_reward"|"multiplier"|"birthday";
export type CampaignAudience = {
  eligible:number;reached:number;comparison:number;max_cost_cents:number;max_cost_if_full_cents:number;
};
export type PointCampaignDraft = {
  id:string;goal:CampaignGoal;
  bonus_points:number;max_customers:number;maximum_bonus_points:number;
  title:string;message:string;display_title:string;display_message:string;
  starts_on:string|null;ends_on:string|null;
  window_days:number;inactive_days:number;near_points:number;multiplier:number;holdout_percent:number;
  status:"draft"|"scheduled"|"live"|"ended";published:boolean;published_at:string|null;
  sending_enabled:false;
  /** Quantas pessoas JÁ receberam o bônus. Era fixo em false; hoje é contagem. */
  points_credited:number;
  audience:CampaignAudience;
  result?:{reached:number;reached_returned:number;comparison:number;comparison_returned:number}|null;
};
export type PointCampaignDraftInput = {
  goal:CampaignGoal;bonus_points:number;max_customers:number;
  title?:string;message?:string;starts_on?:string|null;ends_on?:string|null;
  window_days?:number;inactive_days?:number;near_points?:number;multiplier?:number;holdout_percent?:number;
};
export type MemberOffer = {
  id:string;goal:CampaignGoal;title:string;message:string;bonus_points:number;
  multiplier:number|null;ends_on:string|null;
};

export type ManualSaleRecord = {
  id:string;channel:"counter";reference:string;participant_id:string|null;
  participant_name:string|null;eligible_amount_cents:number;reported_paid_at:string;
  evidence_reference:string;state:"awaiting_member"|"awaiting_review"|"verified_manual"|"rejected";
  created_at:string;reviewed_at:string|null;submitted_by_me:boolean;
  reviewed_by_me:boolean;review_mode:"self_review"|"another_operator"|null;
  review_note:string|null;
  suggested_participant?:{id:string;display_name:string;phone_last4:string|null;can_link?:boolean}|null;
  points_credited:false;cashback_credited:false;
  /* Piloto de pontos no balcão (opcionais para respostas antigas). */
  points_issued?:number|null;points_unlock_at?:string|null;
  points_preview?:number;points_capped?:boolean;
  redemption?:{title:string;points:number;discount_cents:number;state:"reserved"|"redeemed"|"cancelled"}|null;
  alerts?:string[];can_undo?:boolean;submitted_by_name?:string|null;
};
export type SiteCoupon={code:string;discount_cents:number;min_order_cents:number;expires_at:string;apply_url:string;
  source:"giftback"|"reward";title:string;state:"issuing"|"issued"|"uncertain"};
export type SiteState={connected:boolean;orders_scope:boolean;coupons_scope:boolean;webhooks:boolean;coupons_server:boolean;
  earning_ready:boolean;coupons_ready:boolean;online_earning:boolean;online_coupons:boolean;coupon_combines:boolean;
  coupons_paused:boolean;coupons_active:number;coupons_used:number;coupons_pending?:number};
export type ClubResults={days:number;program:ProgramInfo;members_active:number;purchases:number;revenue_cents:number;buyers:number;
  came_back:number;issued:number;used:number;expired:number;reversed:number;discount_cents:number;pulled_revenue_cents:number;
  cost_bps:number|null;open:{pending:number;available:number;reserved:number};months:{month:string;issued:number;used:number}[];
  counter:{sales:number;with_member:number;member_cents:number;other_cents:number};causal_claim:false;
  funnel:SiteFunnel};
/** Pedido que chegou x pedido que virou crédito. Mede o que a tela do clube
 *  não contava: integração verde e resultado zero ao mesmo tempo. */
export type SiteFunnel={
  days:number;orders_arrived:number;sales_recorded:number;credited:number;missed:number;
  members_active:number;headline:string;
  blocked:{state:string;count:number;reason:string;what_to_do:string}[];
};
export type ProgramInfo={mode:"points"}|{mode:"giftback";percent_bps:number;cap_cents:number;min_order_cents:number;validity_days:number;hold_days:number};
export type ProgramModeState={
  mode:"points"|"giftback";saved:boolean;giftback_bps:number;giftback_cap_cents:number;
  giftback_min_order_cents:number;giftback_validity_days:number;giftback_hold_days:number;average_ticket_cents?:number;
  /** Carência mínima exigida para liberar o modo comercial nos canais do site.
   *  Vem do backend para não existirem dois números que divergem com o tempo. */
  site_min_hold_days?:number;
  /** Se a carência pesa no comercial DESTA loja. Só vale para loja da Nuvemshop
   *  que ganha crédito ou emite cupom pelo site. */
  hold_affects_commercial?:boolean;
};
export type ProgramModeInput=Omit<ProgramModeState,
  "saved"|"average_ticket_cents"|"site_min_hold_days"|"hold_affects_commercial">;
export type CounterWallet={
  program?:ProgramInfo;credit?:{available_cents:number;min_order_cents:number;in_site_coupon_cents?:number}|null;
  pilot_active:boolean;available:number;pending:number;reserved:number;next_expiry?:string|null;
  rewards:{id:string;title:string;points_cost:number;discount_cents:number;min_order_cents:number;affordable:boolean;exhausted:boolean}[];
  next_reward:{title:string;points_cost:number;missing:number;discount_cents:number}|null;
};
export type CounterPilotState={
  allowed:boolean;active:boolean;per_sale_cap_points:number;budget_points:number;issued_points:number;
  activated_at:string|null;paused_at:string|null;
  rule:{points:number;per_cents:number;hold_days:number;validity_days:number}|null;counter_rewards:number;site_rewards?:number;
  program?:ProgramInfo;notices?:{reachable_members:number;emails_queued:number};site?:SiteState|null;
  operation?:OperationState;channels?:ClubChannels;
};
export type OperationState={mode:"test"|"commercial";max_per_sale:number;max_budget:number;commercial_at:string|null;
  blockers:string[];effective_per_sale?:number;effective_budget?:number};
export type ManualSaleInput = {
  reference:string;eligible_amount_cents:number;
  participant_id:string|null;reported_paid_at:string;evidence_reference:string;
  customer_phone?:string;reward_id?:string;use_credit?:boolean;
};
export type PhoneMatch={id:string;display_name:string;phone_last4:string|null;status:string};
export type ManualSaleList = {
  mode:"manual_review_only"|"pilot_points";points_credited:false;items:ManualSaleRecord[];
  pilot_active?:boolean;average_ticket_cents?:number;program?:ProgramInfo;channels?:ClubChannels;
};
export type ManualSaleResult = {
  already_recorded:boolean;sale:ManualSaleRecord;
};
export type ManualSaleReviewResult = {
  sale:ManualSaleRecord;manual_evidence_reviewed:true;
  review_mode:"self_review"|"another_operator";
  independent_payment_proof:false;points_credited:boolean;points?:number;points_reason?:string;
};
export type PointRuleDraft = {
  version:number;points:number;per_cents:number;hold_days:number;validity_days:number;
};
export type PointRuleDraftResult = PointRuleDraft & {
  mode:"draft_only";activation_available:false;
  example_for_100_reais:number;points_credited:false;
};

export type ParticipantDetail = {
  participant:ProgramParticipant;
  profile:{email_verified:boolean;marketing_opt_in:boolean;birth_day:number|null;birth_month:number|null;terms_version:string};
  sales:{id:string;channel:string;reference:string;amount_cents:number;at:string|null;state:string;order_status:string}[];
  offers:MemberOffer[];program?:ProgramInfo;channels?:ClubChannels;
  wallet?:ClientWallet;awaiting_review?:number;
};
/** Saldo da cliente por situação (ledger). A liberação é automática pelo prazo da regra. */
export type ClientWallet = {
  available:number;pending:number;reserved:number;
  next_release:{at:string;amount:number}|null;next_expiry:{at:string;amount:number}|null;
  recent:{id:string;kind:string;label:string;status:string;delta:number;amount:number;at:string}[];
};
export type ProgramParticipant = {
  id: string;
  phone_last4?: string|null;
  customer_reference: string;
  nuvemshop_customer_linked:boolean;
  manual_sales_count:number;
  manual_sales_reviewed:number;
  manual_sales_pending:number;
  manual_sales_reported_cents:number;
  last_manual_sale_at:string|null;
  display_name: string;
  contact_email: string;
  status: "active" | "paused";
  consented_at: string;
  joined_at: string;
  last_program_activity_at: string | null;
  consent_channel: "customer_portal" | "storefront_opt_in";
  points_balance: number | null;
  points_pending: number | null;
  points_status: "not_active" | "ledger_only";
  cashback_balance_cents: number | null;
  cashback_pending_cents: number | null;
  cashback_reserved_cents: number | null;
  balance_status: "not_implemented" | "ledger_only";
};

export type ClubTier={id:string;name:string;minimum_spend_cents:number;multiplier_bps:number;
  /** Participantes ativas que estão neste nível agora. */ members:number};
export type ClubTierInput={name:string;minimum_spend_cents:number;multiplier_bps:number};
export type ClubTierList={items:ClubTier[];max_tiers:number;has_entry_tier:boolean;
  members_without_tier:number;active_members:number;grants_no_balance:true};

export type CashbackWalletView = {
  mode: "ledger_read_only";
  balance_status: "not_implemented" | "ledger_only";
  balances: null | {
    pending_cents: number; available_cents: number; reserved_cents: number;
  };
  events: Array<{
    id: string; kind: "accrual" | "release" | "reserve" |
      "cancel_reservation" | "redeem" | "expire" |
      "reverse_pending" | "reverse_available";
    amount_cents: number; rule_version: string; created_at: string;
  }>;
  events_limit: 20;
  redemption_enabled: false;
  note: string;
};

export type ProgramTerms = {
  id: string; version: string; title: string; body: string;
  privacy_notice: string; approved_at: string;
};
export type ProgramTermsStatus = {
  mode: "approval_required";
  public_signup_enabled: boolean;
  signup_blockers?: string[];
  terms: ProgramTerms | null;
};
export type CustomerLinkApproved = {
  status:"linked"; already_linked:boolean; participant_id:string;
  cashback_enabled:false; orders_modified:false; message:string;
};

export type CustomerMatchPreview = {
  mode: "read_only_customer_match_preview";
  status: "one_exact_match" | "not_found" | "ambiguous";
  customer_id: string | null; email_verified: true;
  tenant_id: string; submission_id: string;
  scope_required: "read_customers"; writes_performed: 0;
  participant_created: false; cashback_enabled: false; note: string;
};

export type EnrollmentPending = {
  id: string; name: string; email: string; terms_version: string;
  accepted_at: string; marketing_opt_in: boolean;
  status: "pending_verification" | "email_verified";
  /** Loja com o clube: por que não entrou sozinha. */
  reason?: "not_activated" | "duplicate" | "existing_needs_review" | null;
};
export type EnrollmentPendingList = {
  mode: "consents_pending_identity_verification";
  total: number; items: EnrollmentPending[]; note: string;
  club?: boolean; awaiting_email?: number;
};
export type InvitationCreated = {
  mode: "invitation_only"; token: string; expires_at: string;
  participant_created: false; cashback_enabled: false; note: string;
};
export type PublicInvitationPreview = {
  mode: "explicit_consent_only"; store_name: string;
  terms: ProgramTerms; expires_at: string;
  identity_verified: false; benefits_active: false;
};
export type PublicStoreProgram = {
  mode: "public_pre_enrollment";
  store_name: string; store_slug: string; terms: ProgramTerms;
  branding?: TenantBranding;
  identity_verification_required: true; benefits_active: false; note: string;
};
export type PublicStoreJoinResult = {
  status: "pending_verification"; participant_created: false;
  cashback_enabled: false; terms_version: string; message: string;
};
export type PublicConsentResult = {
  status: "pending_verification"; receipt_id: string; terms_version: string;
  participant_created: false; cashback_enabled: false; message: string;
};

export type ParticipantDirectoryResponse = {
  source: "verified_opt_in_only";
  data_status: "no_enrollment_channel" | "consent_verified";
  summary: { total: number; active: number; paused: number };
  total_filtered: number;
  limit: number;
  offset: number;
  items: ProgramParticipant[];
  note: string;
};

export type RecentOrdersPreview={
  mode:"read_only";source:"nuvemshop_live_read_only";
  items:PaidOrderInspection[];page:1;page_size:10;
  points_credited:false;coupons_created:false;read_only:true;note:string;
};

export type PaidOrderInspection = {
  order_id:string;order_number?:string|null;source:"nuvemshop_live_read_only";
  order_status:"open"|"closed"|"cancelled";
  payment_status:"pending"|"authorized"|"paid"|"partially_paid"|"abandoned"|"refunded"|"partially_refunded"|"voided"|"expired"|"chargeback";
  paid_at:string|null;reported_total_cents:number;currency:string;
  reported_customer_paid_cents:number|null;
  reported_payment_differs_from_total:boolean|null;
  reported_paid_amount_is_not_psp_proof:true;
  participant_verified:boolean;participant_name?:string;club_units?:number;
  review_status:"blocked_cancelled"|"blocked_refund"|"blocked_chargeback"|"not_paid"|
    "payment_date_missing"|"customer_not_verified"|
    "manual_payment_review"|"reported_paid_amount_review"|
    "reported_paid_requires_reconciliation";
  credit_eligible:false;cashback_created:false;writes_performed:0;
  note:string;
};

export type NuvemshopConnectionStatus = {
  configured: boolean;
  connected: boolean;
  order_verification?: {
    order_scope_granted:boolean;
    preview_enabled:boolean;read_only_preview_available:boolean;
    live_cashback_enabled:false;signed_event_inbox_enabled:boolean;
    event_receipt_does_not_verify_payment:true;
  };
  connection_check?: {
    next_step: "activate_tenant" | "configure_app" | "authorize_store" |
      "grant_read_products_and_reinstall" | "verify_catalog_with_live_get" | "reinstall_app";
    installation_recorded: boolean;
    catalog_scope_granted: boolean;
    live_access_checked: false;
    live_access_check_available: boolean;
    permissions_must_be_changed_in_partner_portal: boolean;
    reinstallation_required_after_scope_change: boolean;
  };
  /** Preenchido pelo webhook app/uninstalled (ISO 8601). */
  uninstalled_at?: string | null;
  /** Último aviso assinado de pedido recebido (ISO 8601). */
  last_order_event_at?: string | null;
  store_id: string | null;
  scope: string | null;
  mode: "read_write_coupons"|"read_only";
  ready_for_write: boolean;
  customer_matching?: {
    preview_enabled: boolean;
    customer_scope_granted: boolean;
    read_only_preview_available: boolean;
    participant_approval_available?: boolean;
    automatic_linking_available?: boolean;
    requires_partner_portal_scope_and_reinstallation: boolean;
    will_activate_participants: false;
    will_credit_cashback: false;
  };
};

export type CatalogDecision = "matched" | "review_required" | "unmapped";
export type CatalogPreviewItem = {
  product_id: string;
  product_name: string;
  variant_id: string;
  sku: string;
  barcode: string;
  price_cents: number | null;
  promotional_price_cents: number | null;
  api_cost_cents: number | null;
  decision: CatalogDecision;
  match_type: "variant_id" | "sku_candidate" | "none";
  local_item_id: string | null;
  local_reference: string | null;
  local_cost_cents: number | null;
  local_verified: boolean;
  issues: string[];
  will_modify_cost: false;
  will_modify_product: false;
};
export type CatalogPreview = {
  mode: "read_only_snapshot_preview" | "read_only";
  source: "operator_supplied_json" | "nuvemshop_live_read_only";
  page?: number;
  empty?: boolean;
  automatically_approved: false;
  writes_performed: 0;
  summary: {
    products: number; variants: number; matched: number;
    review_required: number; unmapped: number;
    missing_api_cost: number; missing_sku: number;
  };
  items: CatalogPreviewItem[];
  warnings: string[];
};

export const merchantApi = {
  listDiscountRewardDrafts:(tenantId:string)=>getJson<{
    mode:"draft_only";activation_available:false;items:DiscountRewardDraft[]
  }>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/reward-drafts/"),
  saveDiscountRewardDraft:(tenantId:string,payload:DiscountRewardDraftInput)=>
    postJson<{mode:"draft_only";reward:DiscountRewardDraft;coupon_created:false}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/reward-drafts/",payload),
  updateDiscountRewardDraft:(tenantId:string,id:string,payload:DiscountRewardDraftInput)=>
    writeJson<{mode:"draft_only";reward:DiscountRewardDraft;coupon_created:false}>(
      "PATCH", "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/reward-drafts/"+encodeURIComponent(id)+"/", payload),
  deleteDiscountRewardDraft:(tenantId:string,id:string)=>
    deleteJson<{deleted:true;id:string}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/reward-drafts/"+encodeURIComponent(id)+"/"),
  setRewardCatalogPublication:(tenantId:string,id:string,published:boolean)=>
    writeJson<{
      reward:DiscountRewardDraft;catalog_published:boolean;
      redemption_enabled:false;coupon_created:false;points_credited:false;points_debited:false
    }>(
      "PATCH","/api/v1/tenants/"+encodeURIComponent(tenantId)+
      "/loyalty/reward-drafts/"+encodeURIComponent(id)+"/publication/",{published}),
  listPointCampaignDrafts:(tenantId:string)=>getJson<{
    mode:string;activation_available:false;items:PointCampaignDraft[]
  }>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/"),
  savePointCampaignDraft:(tenantId:string,payload:PointCampaignDraftInput)=>
    postJson<{mode:"draft_only";campaign:PointCampaignDraft;messages_sent:false}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/",payload),
  updatePointCampaignDraft:(tenantId:string,id:string,payload:PointCampaignDraftInput)=>
    writeJson<{mode:"draft_only";campaign:PointCampaignDraft;messages_sent:false}>(
      "PATCH", "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/"+encodeURIComponent(id)+"/", payload),
  previewCampaignAudience:(tenantId:string,payload:PointCampaignDraftInput)=>
    postJson<{audience:CampaignAudience;saved:false}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/audience/",payload),
  publishPointCampaign:(tenantId:string,id:string,published:boolean)=>
    postJson<{campaign:PointCampaignDraft;messages_sent:false}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/"+encodeURIComponent(id)+"/publish/",{published}),
  /** Paga o bônus. Separado de publicar de propósito: publicar mostra, creditar
      mexe no ledger. Devolve quantos receberam e quantos ficaram sem orçamento. */
  creditPointCampaign:(tenantId:string,id:string)=>
    postJson<{campaign:PointCampaignDraft;messages_sent:false;
      granted:number;points:number;skipped_budget:number;budget_left:number}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/"+encodeURIComponent(id)+"/credit/",{}),
  deletePointCampaignDraft:(tenantId:string,id:string)=>
    deleteJson<{deleted:true;id:string}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-campaign-drafts/"+encodeURIComponent(id)+"/"),
  getReferralProgram:(tenantId:string)=>
    getJson<ReferralProgram>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/referral/"),
  saveReferralProgram:(tenantId:string,body:ReferralProgramInput)=>
    writeJson<ReferralProgram>("PUT","/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/referral/",body),
  listClubTiers:(tenantId:string)=>getJson<ClubTierList>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/club-tiers/"),
  createClubTier:(tenantId:string,payload:ClubTierInput)=>
    postJson<ClubTierList&{tier:ClubTier}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/club-tiers/",payload),
  updateClubTier:(tenantId:string,id:string,payload:ClubTierInput)=>
    writeJson<ClubTierList&{tier:ClubTier}>(
      "PATCH","/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/club-tiers/"+encodeURIComponent(id)+"/",payload),
  deleteClubTier:(tenantId:string,id:string)=>
    deleteJson<ClubTierList&{deleted:true}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/club-tiers/"+encodeURIComponent(id)+"/"),
  listManualSales: (tenantId:string)=>getJson<ManualSaleList>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/"),
  createManualSale: (tenantId:string,data:ManualSaleInput)=>postJson<ManualSaleResult>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/",data),
  findParticipantByPhone: (tenantId:string,phone:string)=>postJson<{match:PhoneMatch|null}>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/by-phone/",{phone}),
  participantDetail: (tenantId:string,participantId:string)=>getJson<ParticipantDetail>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/"+encodeURIComponent(participantId)+"/"),
  setParticipantStatus: (tenantId:string,participantId:string,status:"active"|"paused")=>postJson<ParticipantDetail>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/"+encodeURIComponent(participantId)+"/status/",{status}),
  setParticipantPhone: (tenantId:string,participantId:string,phone:string)=>postJson<{participant:PhoneMatch}>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/"+encodeURIComponent(participantId)+"/phone/",
    {phone,customer_informed:true}),
  linkManualSale: (tenantId:string,saleId:string,participantId:string)=>
    postJson<{sale:ManualSaleRecord;identity_status:string;payment_verified:false;points_credited:false}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/"+
      encodeURIComponent(saleId)+"/link/",{participant_id:participantId}),
  reviewManualSale: (tenantId:string,saleId:string,decision:"approve"|"reject",note:string)=>
    postJson<ManualSaleReviewResult>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/"+
      encodeURIComponent(saleId)+"/review/",{decision,note}),
  confirmManualSales: (tenantId:string,ids:string[])=>
    postJson<{confirmed:string[];skipped:string[];points:number}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/confirm-batch/",{ids}),
  removeManualSale: (tenantId:string,saleId:string,reason:string)=>postJson<{removed:true;returned?:number;reversed?:number;recovered?:number}>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/"+encodeURIComponent(saleId)+"/remove/",{reason}),
  createParticipant: (tenantId:string,data:{name:string;email:string;phone?:string;authorized:boolean})=>
    postJson<ParticipantDetail&{email_confirmation:"sent"|"confirmed"}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/new/",data),
  removeParticipant: (tenantId:string,participantId:string,reason:string)=>postJson<{removed:true;reversed:number}>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/participants/"+encodeURIComponent(participantId)+"/remove/",{confirm:true,reason}),
  undoManualSale: (tenantId:string,saleId:string)=>postJson<{sale:ManualSaleRecord}>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/manual/"+encodeURIComponent(saleId)+"/undo/",{}),
  counterWallet: (tenantId:string,participantId:string)=>getJson<CounterWallet>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/counter/participants/"+encodeURIComponent(participantId)+"/wallet/"),
  team: (tenantId:string)=>getJson<TeamView>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/team/"),
  addTeamMember: (tenantId:string,email:string,role:TeamRole)=>
    postJson<{member:TeamMember}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/team/",{email,role}),
  changeTeamRole: (tenantId:string,membershipId:string,role:TeamRole)=>
    writeJson<{member:TeamMember}>("PATCH",
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/team/"+encodeURIComponent(membershipId)+"/",
      {role}),
  removeTeamMember: async (tenantId:string,membershipId:string)=>{
    const csrf=cookie("csrftoken");
    if(!csrf) throw new ApiError("Sessão de segurança não iniciada. Atualize a página.",403);
    const response=await requestWithTimeout(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/team/"+encodeURIComponent(membershipId)+"/",
      {method:"DELETE",credentials:"same-origin",headers:{"X-CSRFToken":csrf}});
    if(!response.ok) await readResponse<unknown>(response);
  },
  storefrontPromo: (tenantId:string)=>getJson<StorefrontPromoView>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/storefront/promo/"),
  saveStorefrontPromo: (tenantId:string,promo:Partial<StorefrontPromo>)=>
    writeJson<{promo:StorefrontPromo}>("PUT",
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/storefront/promo/",promo),
  billingPlans: (tenantId:string)=>getJson<BillingView>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/billing/plans/"),
  chooseBillingPlan: (tenantId:string,planCode:string)=>
    postJson<{subscription:SubscriptionView;payment:PaymentOptions}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/billing/choose/",{plan_code:planCode}),
  payBillingPlan: (tenantId:string,planCode:string,method:"card"|"pix"|"boleto")=>
    postJson<{checkout_url:string;method:string;renews:boolean}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/billing/pay/",
      {plan_code:planCode,method}),
  clubResults: (tenantId:string,days:30|90)=>getJson<ClubResults>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/results/?days="+days),
  programMode: (tenantId:string)=>getJson<ProgramModeState>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/program-mode/"),
  saveProgramMode: (tenantId:string,data:ProgramModeInput)=>postJson<ProgramModeState>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/program-mode/",data),
  counterPilot: (tenantId:string)=>getJson<CounterPilotState>(
    "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/pilot/"),
  setCounterPilot: (tenantId:string,data:{active?:boolean;per_sale_cap_points?:number;budget_points?:number;
    online_earning?:boolean;online_coupons?:boolean;coupon_combines?:boolean;coupons_paused?:boolean;counter_enabled?:boolean})=>
    postJson<CounterPilotState>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/sales/pilot/",data),
  getPointRuleDraft: (tenantId:string)=>getJson<{
    mode:"draft_only";activation_available:false;rule:PointRuleDraft|null
  }>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-rule-draft/"),
  savePointRuleDraft: (tenantId:string,rule:Omit<PointRuleDraft,"version">)=>
    postJson<PointRuleDraftResult>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/loyalty/point-rule-draft/",rule),
  getTenantPrivacyRequests: (tenantId:string) =>
    getJson<PrivacyRequestsSummary>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/privacy/requests/"
    ),
  downloadPrivacyReport: async (tenantId:string, requestId:string) => {
    const csrf=cookie("csrftoken");
    if(!csrf)throw new ApiError("Sua sessão expirou. Atualize a página.",403);
    const response=await fetch(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+
      "/privacy/requests/"+encodeURIComponent(requestId)+"/report/",{
        method:"POST",credentials:"same-origin",cache:"no-store",
        headers:{"Content-Type":"application/json","X-CSRFToken":csrf},
        body:"{}",
      }
    );
    if(!response.ok)await readResponse<never>(response);
    return {
      blob:await response.blob(),
      digest:response.headers.get("X-Fideliza-Report-Digest")||"",
      complete:response.headers.get("X-Fideliza-Report-Complete")==="true",
    };
  },
  confirmPrivacyReport: (tenantId:string, requestId:string, digest:string) =>
    postJson<{status:"completed";message:string}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+
      "/privacy/requests/"+encodeURIComponent(requestId)+"/confirm/",
      {confirm:true,digest}
    ),
  getTenantSettings: (tenantId:string) =>
    getJson<TenantPreferences>("/api/v1/tenants/"+encodeURIComponent(tenantId)+"/settings/"),
  saveTenantBranding: (tenantId:string, expectedVersion:number, input:TenantBranding) =>
    writeJson<TenantPreferencesSaved>(
      "PATCH","/api/v1/tenants/"+encodeURIComponent(tenantId)+"/settings/",
      {...input, expected_version:expectedVersion}
    ),
  setClubAddress: (tenantId:string, slug:string) =>
    postJson<{slug:string;updated:boolean}>(
      "/api/v1/tenants/"+encodeURIComponent(tenantId)+"/settings/address/",{slug}),
  getSession: () => getJson<SessionInfo>("/api/v1/auth/session/"),
  listParticipants: (tenantId: string, opts?: {
    q?: string; status?: "active" | "paused" | "all"; offset?: number
  }) => {
    const query = new URLSearchParams();
    if (opts?.q) query.set("q", opts.q);
    if (opts?.status && opts.status !== "all") query.set("status", opts.status);
    query.set("offset", String(opts?.offset || 0));
    return getJson<ParticipantDirectoryResponse>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/participants/?" + query.toString()
    );
  },
  currentProgramTerms: (tenantId: string) =>
    getJson<ProgramTermsStatus>("/api/v1/tenants/" + encodeURIComponent(tenantId) + "/program-terms/"),
  approveProgramTerms: (tenantId: string, input: {version:string;title:string;body:string;privacy_notice:string}) =>
    postJson<ProgramTermsStatus>("/api/v1/tenants/" + encodeURIComponent(tenantId) + "/program-terms/",input),
  createEnrollmentInvitation: (tenantId: string) =>
    postJson<InvitationCreated>("/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/enrollment-invitations/",{}),
  pendingEnrollments: (tenantId: string) =>
    getJson<EnrollmentPendingList>("/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/enrollment-submissions/"),
  previewCustomerMatch: (tenantId:string, submissionId:string) =>
    postJson<CustomerMatchPreview>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/enrollment-submissions/" + encodeURIComponent(submissionId) +
      "/customer-match/preview/", {}
    ),
  activateEnrollment: (tenantId:string, submissionId:string) =>
    postJson<{outcome:string;participant_id:string}>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/enrollment-submissions/" + encodeURIComponent(submissionId) + "/activate/", {}),
  approveCustomerLink: (tenantId:string, submissionId:string, customerId:string) =>
    postJson<CustomerLinkApproved>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/enrollment-submissions/" + encodeURIComponent(submissionId) +
      "/customer-match/approve/", {customer_id:customerId, confirm:true}
    ),
  /** Fim da instalação pela loja de aplicativos: liga a loja a quem está logado. */
  claimInstall:(token:string,storeName?:string)=>
    postJson<{tenant_id:string;store_slug:string;store_name:string;store_id:string}>(
      "/api/v1/nuvemshop/install/claim/",
      storeName?{token,store_name:storeName}:{token}),
  recentNuvemshopOrders:(tenantId:string)=>
    getJson<RecentOrdersPreview>("/api/v1/tenants/"+
      encodeURIComponent(tenantId)+"/nuvemshop/orders/recent/preview/"),
  inspectPaidOrder:(tenantId:string,orderId:string)=>
    getJson<PaidOrderInspection>("/api/v1/tenants/"+
      encodeURIComponent(tenantId)+"/nuvemshop/orders/"+
      encodeURIComponent(orderId)+"/preview/"),
  inspectPaidOrderNumber:(tenantId:string,orderNumber:string)=>
    getJson<PaidOrderInspection>("/api/v1/tenants/"+
      encodeURIComponent(tenantId)+"/nuvemshop/orders/by-number/preview/?number="+
      encodeURIComponent(orderNumber)),
  nuvemshopStatus: (tenantId: string) =>
    getJson<NuvemshopConnectionStatus>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/nuvemshop/status/"
    ),
  beginNuvemshopOAuth: (tenantId: string) =>
    postJson<{ authorize_url: string; expires_in_seconds: number; mode: "read_products_only" }>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/nuvemshop/connect/", {}
    ),
  previewLiveNuvemshop: (tenantId: string, page: number = 1) =>
    getJson<CatalogPreview>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/nuvemshop/catalog/preview/?page=" + encodeURIComponent(String(page))
    ),
  reconcileCatalog: (tenantId: string, products: unknown[]) =>
    postJson<CatalogPreview>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/catalog/reconcile-preview/",
      { products }
    ),
  listCosts: (tenantId: string, opts?: { q?: string; status?: CostReviewStatus | ""; offset?: number }) => {
    const path = "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/cost-items/";
    const params = new URLSearchParams();
    if (opts?.q) params.set("q", opts.q);
    if (opts?.status) params.set("status", opts.status);
    params.set("limit", "30");
    params.set("offset", String(opts?.offset || 0));
    return getJson<CostList>(path + "?" + params.toString());
  },
  createCost: (tenantId: string, data: CostItemInput) =>
    postJson<CostItem>("/api/v1/tenants/" + encodeURIComponent(tenantId) + "/cost-items/", data),
  updateCost: (tenantId: string, itemId: string, data: CostItemInput) =>
    writeJson<CostItem>("PATCH", "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/cost-items/" + encodeURIComponent(itemId) + "/", data),
  costHistory: (tenantId: string, itemId: string) =>
    getJson<{ item_id: string; history: CostHistoryEntry[] }>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/cost-items/" + encodeURIComponent(itemId) + "/history/"
    ),
  login: (email: string, password: string) =>
    postJson<{ authenticated: true; tenants: Store[] }>("/api/v1/auth/login/", { email, password }),
  registerMerchant: (data:{name:string;store_name:string;email:string;password:string}) =>
    postJson<{detail:string}>("/api/v1/auth/register/",data),
  resendMerchantEmail: (email:string) =>
    postJson<{detail:string}>("/api/v1/auth/register/resend/",{email}),
  confirmMerchant: (token:string) =>
    postJson<{authenticated:true;store_linked:true;store_id:string;detail:string}>(
      "/api/v1/auth/register/confirm/",{token}),
  requestMerchantReset: (email:string) =>
    postJson<{detail:string}>("/api/v1/auth/password-reset/request/",{email}),
  confirmMerchantReset: (token:string,password:string) =>
    postJson<{detail:string}>("/api/v1/auth/password-reset/confirm/",{token,password}),
  logout: () => postJson<{ authenticated: false }>("/api/v1/auth/logout/", {}),
  listCampaignDrafts: (tenantId: string) =>
    getJson<CampaignDraftList>("/api/v1/tenants/" + encodeURIComponent(tenantId) + "/campaign-drafts/"),
  createCampaignDraft: (tenantId: string, input: CampaignDraftInput) =>
    postJson<CampaignDraft>("/api/v1/tenants/" + encodeURIComponent(tenantId) + "/campaign-drafts/", input),
  updateCampaignDraft: (tenantId: string, draftId: string, expectedVersion: number, input: CampaignDraftInput) =>
    writeJson<CampaignDraft>("PATCH",
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/campaign-drafts/" +
      encodeURIComponent(draftId) + "/", {...input, expected_version: expectedVersion}),
  simulateBenefit: (tenantId: string, draftId: string, input: BenefitScenarioInput) =>
    postJson<BenefitScenarioResult>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) +
      "/campaign-drafts/" + encodeURIComponent(draftId) + "/simulate/", input
    ),
  previewCampaign: (tenantId: string, input: CampaignPlanInput) =>
    postJson<CampaignPlanResult>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/campaign-plans/preview/",
      input
    ),
  simulate: (tenantId: string, input: MarginInput) =>
    postJson<MarginResult>(
      "/api/v1/tenants/" + encodeURIComponent(tenantId) + "/margin-simulations/",
      input
    )
};

export type MemberClubPublic = {
  store_name:string; store_slug:string;
  branding:{program_name:string;primary_color:string;accent_color:string;support_email:string};
  terms:ProgramTerms|null;
  signup_available:boolean;points_enabled:boolean;rewards_enabled:boolean;redemption_enabled:boolean;
  published_rewards?:MemberClubReward[];
  earning?:{points:number;per_cents:number;hold_days:number;validity_days:number}|null;program?:ProgramInfo;
  channels?:ClubChannels;
};
/* Onde o clube funciona na loja. Sem o campo (servidor antigo), vale o comportamento com balcão. */
export type ClubChannels={site:boolean;counter:boolean};
export type MemberClubReward = {
  id:string;title:string;points_cost:number;discount_cents:number;
  min_order_cents:number;redemption_unit:"points"|"cashback";status:"available"|"locked"|"paused"|"sold_out";
  points_missing:number|null;redemption_enabled:boolean;
  /** Loja com o clube: decisão única do servidor (a mesma que o cupom do site e o vale do caixa exigem). */
  availability?:RewardAvailability;
};
/** Assinatura da loja. Atraso para só o crédito novo: resgate e extrato seguem. */
export type SubscriptionView = {
  plan:{code:string;name:string;price_cents:number;max_participants:number|null}|null;
  provider?:"nuvemshop"|"mercadopago"|"manual";
  state?:"trialing"|"active"|"past_due"|"canceled"|null;
  state_label?:string;
  trial_ends_at?:string|null;period_end?:string|null;
  grants_allowed:boolean;blockers:string[];
};
export type RewardAvailability = {
  state:"ready"|"waiting"|"missing"|"paused"|"sold_out"|"unavailable";missing:number;site:boolean;counter:boolean;
};
export type RedeemChannels = {paused:boolean;site:boolean;counter:boolean};
export type MemberProfile = {
  display_name:string;email:string;phone_last4:string;
  birth_day:number|null;birth_month:number|null;marketing_opt_in:boolean;
};
export type MemberProfileInput = Partial<{name:string;phone:string;birth_day:number|null;birth_month:number|null;marketing_opt_in:boolean}>;
export type MemberClubPrivate = {
  store_name:string;display_name:string;phone_last4?:string;
  email?:string;birth_day?:number|null;birth_month?:number|null;marketing_opt_in?:boolean;
  session_expires_at?:string;offers?:MemberOffer[];
  status:"active"|"paused"|"awaiting_link";joined_at:string|null;
  terms:ProgramTerms;
  points_balance:number|null;points_pending:number|null;points_expiring:number|null;
  redeem?:RedeemChannels|null;
  points_status:"not_active"|"ledger_only"|"verified"|"counter";
  redemption_place?:"counter"|"site"|null;program?:ProgramInfo;channels?:ClubChannels;
  site?:{coupons_enabled:boolean;coupons:SiteCoupon[]}|null;
  available_rewards:MemberClubReward[];
  transactions:Array<{id:string;kind:string;points_delta:number;created_at:string;description:string}>;
  redemption_enabled:boolean;orders_verified:boolean;note:string;
  vip_level?:string|null;vip_next_level?:string|null;vip_progress_percent?:number|null;
  /** Multiplicador do nível dela, em bps. 10000 = taxa normal. */
  vip_multiplier_bps?:number|null;
  cashback_balance_cents?:number|null;cashback_pending_cents?:number|null;
  cashback_status?:"ledger_only"|"not_active";
  missions?:Array<{id:string;title:string;state:"eligible"|"planned"}>;
};

export type EmailActionResult = {
  status: "email_verified" | "withdrawn";
  identity_verified_in_nuvemshop: boolean;
  participant_created: boolean;
  cashback_enabled: false;
  club_slug?: string | null;
  message: string;
};

export type ReferralProgram={active:boolean;referrer_points:number;friend_points:number;
  minimum_purchase_cents:number;settled:number;waiting:number;
  pays_on_first_purchase:true;grants_no_balance:true};
export type ReferralProgramInput={active:boolean;referrer_points:number;friend_points:number;
  minimum_purchase_cents:number};
/** O convite da cliente. available:false quando a loja não ligou a indicação. */
export type MemberReferral={available:false}|{available:true;code:string;
  referrer_points:number;friend_points:number;minimum_purchase_cents:number;
  invited:number;settled:number;points_earned:number;can_use_a_code:boolean};

export const publicEnrollmentApi = {
  club:(slug:string)=>getJson<MemberClubPublic>("/api/v1/public/clubs/"+encodeURIComponent(slug)+"/"),
  clubMe:(slug:string)=>getJson<MemberClubPrivate>("/api/v1/public/clubs/"+encodeURIComponent(slug)+"/me/"),
  clubReferral:(slug:string)=>
    getJson<MemberReferral>("/api/v1/public/clubs/"+encodeURIComponent(slug)+"/indicacao/"),
  clubUseReferral:(slug:string,code:string)=>
    postJson<{accepted:true;friend_points:number;minimum_purchase_cents:number}>(
      "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/indicacao/usar/",{code}),
  clubRequestAccess:(slug:string,email:string)=>postJson<{status:"accepted"}>(
    "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/access/request/",{email}),
  clubConfirmAccess:(slug:string,token:string,remember=false)=>postJson<{authenticated:true}>(
    "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/access/confirm/",{token,remember}),
  clubEnterWithCode:(slug:string,email:string,code:string,remember:boolean)=>postJson<{authenticated:true}>(
    "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/access/code/",{email,code,remember}),
  clubUpdateProfile:(slug:string,data:MemberProfileInput)=>writeJson<{profile:MemberProfile;updated:true}>(
    "PATCH","/api/v1/public/clubs/"+encodeURIComponent(slug)+"/me/profile/",data),
  clubCreateCoupon:(slug:string,rewardId?:string)=>postJson<{coupon:SiteCoupon}>(
    "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/coupons/",rewardId?{reward_id:rewardId}:{}),
  clubExportUrl:(slug:string)=>"/api/v1/public/clubs/"+encodeURIComponent(slug)+"/me/export/",
  clubLogout:(slug:string)=>postJson<{authenticated:false}>(
    "/api/v1/public/clubs/"+encodeURIComponent(slug)+"/logout/",{}),
  requestWithdrawal: (slug:string,email:string) =>
    postJson<{status:"accepted";message:string}>(
      "/api/v1/public/programs/"+encodeURIComponent(slug)+"/withdraw-request/",
      {email}
    ),
  confirmEmailAction: (token:string,action:"verify"|"withdraw") =>
    postJson<EmailActionResult>("/api/v1/public/enrollment/email-action/",
      {token,action}),
  store: (slug:string) =>
    getJson<PublicStoreProgram>("/api/v1/public/programs/"+encodeURIComponent(slug)+"/"),
  joinStore: (slug:string,data:{
    name:string;email:string;terms_version:string;
    accepted_terms:boolean;marketing_opt_in:boolean;phone?:string;
  }) => postJson<PublicStoreJoinResult>(
    "/api/v1/public/programs/"+encodeURIComponent(slug)+"/join/",data),
  prepareCsrf: () => merchantApi.getSession(),
  preview: (token:string) =>
    postJson<PublicInvitationPreview>("/api/v1/public/enrollment/preview/",{token}),
  accept: (data:{
    token:string;name:string;email:string;accepted_terms:boolean;marketing_opt_in:boolean;
  }) => postJson<PublicConsentResult>("/api/v1/public/enrollment/accept/",data)
};

/** Painel do operador da plataforma. Só superusuário; o Django recusa o resto. */
export type OperatorAttention = {
  level:"alto"|"medio"|"baixo";
  code:string;
  text:string;
};
export type OperatorStore = {
  slug:string; name:string; platform:string; status:string; status_label:string;
  created_at:string;
  club:{
    configured:boolean; active:boolean; mode:string|null; commercial:boolean;
    counter_enabled:boolean; online_earning:boolean;
    blockers:string[]; commercial_readiness:string[];
  };
  subscription:SubscriptionView;
  plan_limit:{active:number;limit:number;over:number}|null;
  signup:{blockers:string[]};
  participants:{active:number;total:number};
  reviews:{pending:number;oldest_at:string|null};
  sales:{total:number;last_at:string|null};
  integration:{
    connected:boolean; connected_at:string|null; store_id:string|null;
    events:number; last_event_at:string|null; stuck_rechecks:number;
  };
  attention:OperatorAttention[];
};
export type OperatorOverview = {
  generated_at:string;
  stores:OperatorStore[];
  totals:{
    stores:number; needs_attention:number; high:number; commercial:number;
    granting:number; participants_active:number; reviews_pending:number;
  };
};
/** Um plano do catálogo, como o operador precisa ver.
 *
 *  `needs_republish` é o campo que importa: o preço aqui mudou, mas o Mercado
 *  Pago continua cobrando `published_price_cents` até alguém republicar. Dois
 *  números discordando sobre dinheiro tem que aparecer na tela, não ficar
 *  implícito. */
export type OperatorPlan = {
  code:string; name:string; price_cents:number; max_participants:number|null;
  active:boolean; published:boolean; needs_republish:boolean;
  published_price_cents:number|null; live_subscriptions:number;
};
export type OperatorPlans = {
  plans:OperatorPlan[];
  states:{value:string;label:string}[];
  providers:{value:string;label:string}[];
  mercadopago_configured:boolean;
};
export type PlanInput = Partial<{
  name:string; price_cents:number; max_participants:number|null; active:boolean;
}>;
export type PlanSaved = {plan:OperatorPlan; warnings:string[]};
export type SubscriptionInput = Partial<{
  plan_code:string; state:string; provider:string;
  trial_days:number; paid_until:string; note:string;
}>;

/** A fila de retaguarda: o que antes só existia no /admin.
 *
 *  Os e-mails chegam mascarados do servidor (`ma•••@exemplo.com`). A tela
 *  nunca recebe o endereço inteiro, então não tem como vazá-lo. */
export type BackofficeLevel = "alto"|"medio"|"baixo";
export type PrivacyRow = {
  id:string; topic:string; topic_label:string; state:string; state_label:string;
  store_id:string; store_name:string|null; days_waiting:number|null; level:BackofficeLevel;
};
export type OrphanRow = {
  email:string; verified_at:string|null; days_waiting:number|null;
  active:boolean; level:BackofficeLevel;
};
export type DivergenceRow = {
  store_slug:string; store_name:string; platform:string;
  installation_store_id:string; tenant_store_id:string|null;
  updated_at:string; level:BackofficeLevel;
};
export type RegistrationAction =
  "cancel_pending"|"block_pending"|"unblock_pending"|"block_confirmed"|"unblock_confirmed";
export type RegistrationRow = {
  id:string; store_name:string; email:string; state_label:string;
  requested_at:string; days_waiting:number|null;
  actions:RegistrationAction[]; level:BackofficeLevel;
};
export type Backoffice = {
  privacy:PrivacyRow[]; orphans:OrphanRow[]; divergences:DivergenceRow[];
  registrations:RegistrationRow[];
  email:{window_hours:number; total:number; failed:number};
  totals:{privacy:number; orphans:number; divergences:number;
          registrations:number; high:number};
};

export const operatorApi = {
  stores: () => getJson<OperatorOverview>("/api/v1/operator/stores/"),
  plans: () => getJson<OperatorPlans>("/api/v1/operator/plans/"),
  setOperation: (slug:string, mode:"test"|"commercial") =>
    postJson<{store_slug:string;mode:string;previous:string}>(
      "/api/v1/operator/stores/"+encodeURIComponent(slug)+"/operation/",
      {mode, confirm:mode.toUpperCase()}),
  setSubscription: (slug:string, changes:SubscriptionInput) =>
    postJson<{store_slug:string;subscription:SubscriptionView}>(
      "/api/v1/operator/stores/"+encodeURIComponent(slug)+"/subscription/",
      {...changes, confirm:"CONFIRMO"}),
  createPlan: (code:string, changes:PlanInput) =>
    postJson<PlanSaved>("/api/v1/operator/plans/", {code, ...changes, confirm:"CONFIRMO"}),
  updatePlan: (code:string, changes:PlanInput) =>
    postJson<PlanSaved>("/api/v1/operator/plans/"+encodeURIComponent(code)+"/",
                        {...changes, confirm:"CONFIRMO"}),
  backoffice: () => getJson<Backoffice>("/api/v1/operator/backoffice/"),
  registrationAction: (id:string, action:RegistrationAction) =>
    postJson<Backoffice>("/api/v1/operator/registrations/"+encodeURIComponent(id)+"/",
                         {action, confirm:"CONFIRMO"}),
  // Palavra própria: publicar manda cobrança para o provedor, salvar não.
  publishPlan: (code:string) =>
    postJson<{plan:OperatorPlan}>(
      "/api/v1/operator/plans/"+encodeURIComponent(code)+"/publish/", {confirm:"PUBLICAR"}),
};

/** Assinatura vista pelo lojista. `payment.automatic` é falso enquanto a
 *  cobrança for Pix conferido à mão: a tela não pode fingir que cobra sozinha. */
export type BillingPlan={code:string;name:string;price_cents:number;max_participants:number|null};
export type PaymentMethod={id:"card"|"pix"|"boleto";label:string;renews:boolean;note:string};
export type PaymentOptions={automatic:boolean;how:string;methods:PaymentMethod[]};

export type BillingView={
  plans:BillingPlan[];trial_days:number;subscription:SubscriptionView;
  over_plan_limit:{active:number;limit:number;over:number}|null;
  payment:PaymentOptions;
};

/** Convite do clube na vitrine da loja. Nasce desligado: vitrine é a loja da
 *  pessoa, e nada aparece lá sem ela ligar. */
export type StorefrontPromo={
  enabled:boolean;layout:"bar"|"card";trigger:"load"|"delay"|"cart";
  delay_seconds:number;headline:string;body:string;cta:string;accent:string;
  frequency_days:number;show_cart_value:boolean;
};
export type StorefrontPromoView={promo:StorefrontPromo;store_id:string|null};

/** Equipe da loja. Papéis existem desde o começo; a tela não existia. */
export type TeamRole="owner"|"admin"|"analyst";
export type TeamMember={
  id:string;user_id:string;name:string;email:string;
  role:TeamRole;role_label:string;since:string;
};
export type TeamView={
  members:TeamMember[];my_membership_id:string;my_role:TeamRole;
  can_manage:boolean;invites_by_email:boolean;
};
