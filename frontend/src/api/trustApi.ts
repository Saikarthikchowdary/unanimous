/** UI M8: rules, dry run, approvals, the audit record, hidden details, alerts, export and erase. */
import { lumiApi } from './lumiApi';
import type {
  Approval,
  AuditPage,
  AuditVerify,
  DataSummary,
  HiddenConversation,
  HiddenItem,
  RuleTestResult,
  TrustAlert,
  TrustRule,
  TrustRules,
  AuditEntry,
} from './types';

const V2 = '/api/v2';

export interface AuditQuery {
  q?: string;
  actor?: string;
  decision?: string;
  since?: string;
  before_id?: number;
}

export const trustApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    getRules: build.query<TrustRules, void>({
      query: () => ({ path: `${V2}/trust/rules` }),
      providesTags: ['Rules'],
    }),
    saveRules: build.mutation<TrustRules, { rules: TrustRule[]; version: number }>({
      query: ({ rules, version }) => ({
        path: `${V2}/trust/rules`,
        method: 'PUT',
        body: {
          rules: rules.map(({ id, who, action, where, decision, limit_usd }) => ({
            id,
            who,
            action,
            where,
            decision,
            limit_usd,
          })),
        },
        headers: { 'If-Match': `"${version}"` },
      }),
      invalidatesTags: ['Rules', 'Audit'],
    }),
    checkRule: build.mutation<{ ok: boolean; problems: Record<string, string> }, TrustRule>({
      query: ({ id, who, action, where, decision, limit_usd }) => ({
        path: `${V2}/trust/rules/check`,
        method: 'POST',
        body: { id, who, action, where, decision, limit_usd },
      }),
    }),
    testRule: build.mutation<
      RuleTestResult,
      { rule: TrustRule; sample: { assistant: string; action: string; target: string } }
    >({
      query: ({ rule: { id, who, action, where, decision, limit_usd }, sample }) => ({
        path: `${V2}/trust/rules/test`,
        method: 'POST',
        body: { rule: { id, who, action, where, decision, limit_usd }, sample },
      }),
    }),
    setDryRun: build.mutation<{ on: boolean; since: string | null }, boolean>({
      query: (on) => ({ path: `${V2}/trust/dry-run`, method: 'PUT', body: { on } }),
      invalidatesTags: ['Status', 'Audit'],
    }),
    wouldDo: build.query<AuditEntry[], void>({
      query: () => ({ path: `${V2}/trust/would-do` }),
      providesTags: ['Audit'],
    }),
    listApprovals: build.query<Approval[], { status?: string } | void>({
      query: (arg) => ({ path: `${V2}/approvals`, query: { status: arg?.status } }),
      providesTags: ['Approval'],
    }),
    decideApproval: build.mutation<Approval, { id: string; approve: boolean }>({
      query: ({ id, approve }) => ({
        path: `${V2}/approvals/${encodeURIComponent(id)}/${approve ? 'approve' : 'deny'}`,
        method: 'POST',
      }),
      invalidatesTags: ['Approval', 'Status', 'Audit', 'Task', 'Event', 'Memory'],
    }),
    getAudit: build.query<AuditPage, AuditQuery>({
      query: (q) => ({ path: `${V2}/audit`, query: { ...q, limit: 100 } }),
      providesTags: ['Audit'],
    }),
    verifyAudit: build.mutation<AuditVerify, void>({
      query: () => ({ path: `${V2}/audit/verify`, method: 'POST' }),
    }),
    getHidden: build.query<{ conversations: HiddenConversation[] }, void>({
      query: () => ({ path: `${V2}/privacy/hidden` }),
      providesTags: ['Privacy'],
    }),
    setHidden: build.mutation<HiddenItem, { id: string; unhide: boolean }>({
      query: ({ id, unhide }) => ({
        path: `${V2}/privacy/hidden/${encodeURIComponent(id)}/${unhide ? 'unhide' : 'hide'}`,
        method: 'POST',
      }),
      invalidatesTags: ['Privacy', 'Audit'],
    }),
    listAlerts: build.query<TrustAlert[], void>({
      query: () => ({ path: `${V2}/alerts` }),
      providesTags: ['Alert'],
    }),
    dismissAlert: build.mutation<unknown, string>({
      query: (id) => ({ path: `${V2}/alerts/${encodeURIComponent(id)}/dismiss`, method: 'POST' }),
      invalidatesTags: ['Alert'],
    }),
    getDataSummary: build.query<DataSummary, void>({
      query: () => ({ path: `${V2}/data/summary` }),
    }),
    exportData: build.mutation<unknown, void>({
      query: () => ({ path: `${V2}/data/export` }),
    }),
    eraseData: build.mutation<{ erased: Record<string, number> }, string>({
      query: (confirm) => ({ path: `${V2}/data/erase`, method: 'POST', body: { confirm } }),
    }),
  }),
});

export const {
  useGetRulesQuery,
  useSaveRulesMutation,
  useCheckRuleMutation,
  useTestRuleMutation,
  useSetDryRunMutation,
  useWouldDoQuery,
  useListApprovalsQuery,
  useDecideApprovalMutation,
  useGetAuditQuery,
  useLazyGetAuditQuery,
  useVerifyAuditMutation,
  useGetHiddenQuery,
  useSetHiddenMutation,
  useListAlertsQuery,
  useDismissAlertMutation,
  useGetDataSummaryQuery,
  useExportDataMutation,
  useEraseDataMutation,
} = trustApi;
